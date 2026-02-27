# =============================================================================
# NOMBRE: Sentinel_Trinity_Sim_1m.py
# VERSIÓN: 8.1 (TRINITY PURO + VALIDACIÓN MICRO 1M)
# DESCRIPCIÓN: Lógica original de Trinity con motor de salida de alta precisión.
# =============================================================================

import pandas as pd
import numpy as np
import os
from datetime import datetime, timedelta

# =============================================================================
# 1. CONFIGURACIÓN (ORIGINAL E INTACTA)
# =============================================================================

class TrinityConfig:
    SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
    PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
    DATA_PATH = os.path.join(PROJECT_ROOT, "data", "historical") + os.sep
    ASSET = "AAVEUSDT"
    
    INITIAL_CAPITAL = 10000.0
    FEE_RATE = 0.0004
    MAX_LEVERAGE = 10.0     
    
    # --- FILTROS (V6.0 CONFIG) ---
    HOUR_START = 7
    HOUR_END = 19
    MIN_SL_PCT = 0.0040    
    RISK_PER_TRADE = 0.02  
    
    MIN_VOLATILITY = 0.002  
    MAX_VOLATILITY = 0.015  

    # --- ESTRATEGIAS ---
    INTRA_ENABLED = True
    SMC_ENABLED = True
    
    # --- GESTIÓN DINÁMICA DE SALIDA ---
    BE_TRIGGER_PCT = 0.017   
    BE_OFFSET_PCT = 0.002    
    
    TP1_TRIGGER_PCT = 0.035  
    TP1_SIZE_PCT = 0.40      
    
    TRAILING_DIST_PCT = 0.012 

# =============================================================================
# 2. SISTEMA DE REPORTE (ORIGINAL)
# =============================================================================

class TrinityReporter:
    def __init__(self, initial_capital):
        self.trades = []
        self.initial_capital = initial_capital
        self.current_balance = initial_capital
        self.max_balance = initial_capital
        
    def log_event(self, trade_id, strategy, side, event_type, price, size, time):
        fee = (price * size) * TrinityConfig.FEE_RATE
        self.trades.append({
            'ID': trade_id,
            'Strategy': strategy,
            'Type': event_type,
            'Time': time,
            'Price': price,
            'Size': size,
            'Fee': fee,
            'Balance_Log': self.current_balance
        })

    def update_balance(self, pnl_net):
        self.current_balance += pnl_net
        if self.current_balance > self.max_balance: self.max_balance = self.current_balance

    def save_report(self):
        if not self.trades: return
        df = pd.DataFrame(self.trades)
        reports_dir = os.path.join(TrinityConfig.PROJECT_ROOT, 'reports')
        if not os.path.exists(reports_dir): os.makedirs(reports_dir)
        filename = os.path.join(reports_dir, f"SENTINEL_TRINITY_1M_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv")
        df.to_csv(filename, index=False)
        
        roi = ((self.current_balance - self.initial_capital) / self.initial_capital) * 100
        print("\n" + "="*60)
        print(f"🚀 REPORTE SENTINEL TRINITY (VALIDACIÓN 1M)")
        print("="*60)
        print(f"💰 Capital Final: ${self.current_balance:,.2f} (ROI: {roi:+.2f}%)")
        print(f"📉 Max Drawdown : {((self.max_balance - self.current_balance)/self.max_balance)*100:.2f}%")
        print(f"📝 Eventos Totales: {len(df)}")
        print(f"💾 Archivo: {filename}")
        print("="*60)

# =============================================================================
# 3. MOTOR DE DATOS (ORIGINAL)
# =============================================================================

class DataEngine:
    @staticmethod
    def load_data(timeframe):
        path = os.path.join(TrinityConfig.DATA_PATH, f"{TrinityConfig.ASSET}_{timeframe}.csv")
        try:
            print(f"⏳ Cargando {timeframe}...")
            df = pd.read_csv(path)
            df.columns = [c.lower().strip() for c in df.columns]
            if 'timestamp' in df.columns:
                try: df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
                except: df['timestamp'] = pd.to_datetime(df['timestamp'])
                df.set_index('timestamp', inplace=True)
            
            # Indicadores Originales Trinity
            df['ema_21'] = df['close'].ewm(span=21).mean()
            df['ema_50'] = df['close'].ewm(span=50).mean()
            df['slope'] = df['ema_50'].diff() / df['close']
            
            delta = df['close'].diff()
            gain = (delta.where(delta > 0, 0)).rolling(14).mean()
            loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
            rs = gain / loss.replace(0, 0.001)
            df['rsi'] = 100 - (100 / (1 + rs))
            
            df['volatility_pct'] = (df['high'] - df['low']) / df['open']
            df['vol_ma'] = df['volume'].rolling(20).mean()
            df['vol_ratio'] = df['volume'] / df['vol_ma'].replace(0, 1)
            
            return df.dropna().sort_index()
        except FileNotFoundError:
            print(f"❌ No se encontró {path}")
            return pd.DataFrame()

# =============================================================================
# 4. CEREBRO (ORIGINAL E INTACTO)
# =============================================================================

class StrategyBrain:
    def check_filters(self, row_15m):
        current_hour = row_15m.name.hour
        if not (TrinityConfig.HOUR_START <= current_hour <= TrinityConfig.HOUR_END): return False
        vol = row_15m['volatility_pct']
        if vol < TrinityConfig.MIN_VOLATILITY or vol > TrinityConfig.MAX_VOLATILITY: return False
        return True

    def check_intraday(self, row_5m, row_15m, row_4h):
        if abs(row_15m['slope']) < 0.00015: return None
        signal = None
        if row_4h['close'] > row_4h['ema_50'] and row_15m['close'] > row_15m['ema_50']:
            if row_5m['low'] <= row_5m['ema_21'] and row_5m['close'] > row_5m['open'] and row_5m['rsi'] < 70:
                signal = {'Side': 'LONG', 'SL': row_5m['low'] * 0.995} 
        elif row_4h['close'] < row_4h['ema_50'] and row_15m['close'] < row_15m['ema_50']:
            if row_5m['high'] >= row_5m['ema_21'] and row_5m['close'] < row_5m['open'] and row_5m['rsi'] > 30:
                signal = {'Side': 'SHORT', 'SL': row_5m['high'] * 1.005}
        return signal

    def check_smc(self, row_15m, row_1d):
        signal = None
        if row_1d['rsi'] < 40 and row_15m['rsi'] < 30 and row_15m['close'] < row_15m['open']:
            signal = {'Side': 'SHORT', 'SL': row_15m['high'] * 1.005}
        elif row_1d['rsi'] > 60 and row_15m['rsi'] > 70 and row_15m['close'] > row_15m['open']:
            signal = {'Side': 'LONG', 'SL': row_15m['low'] * 0.995}
        return signal

# =============================================================================
# 5. SIMULADOR (MODIFICADO: MOTOR 1M)
# =============================================================================

class SentinelSimulator:
    def __init__(self):
        print(f"\n🚀 SENTINEL TRINITY V8.1 (MOTOR 1M)")
        print(f"   - Gestión Minuto a Minuto activada.")
        
        self.reporter = TrinityReporter(TrinityConfig.INITIAL_CAPITAL)
        self.brain = StrategyBrain()
        self.active_trades = []
        self.trade_count = 0

    def run(self):
        # Carga de datos
        df_1m = DataEngine.load_data('1m') # NUEVO: Carga obligatoria de 1m
        df_5m = DataEngine.load_data('5m')
        df_15m = DataEngine.load_data('15m')
        df_4h = DataEngine.load_data('4h')
        df_1d = DataEngine.load_data('1d')
        
        if df_5m.empty or df_1m.empty: 
            print("❌ Faltan datos críticos (1m o 5m).")
            return

        # Pre-cálculo para velocidad (Optimización SearchSorted)
        times_1m = df_1m.index.values

        print(f"⚡ Simulando {len(df_5m)} velas de 5m con validación interna de 1m...")
        
        for i in range(1, len(df_5m)):
            if self.reporter.current_balance < 500: 
                print("💀 Cuenta quemada (<$500).")
                break
            
            row_5m = df_5m.iloc[i]
            current_time = row_5m.name
            next_time = current_time + timedelta(minutes=5)

            # --- 1. GESTIÓN MICRO (1m) ---
            # Buscamos las velas de 1m que ocurrieron DURANTE esta vela de 5m
            idx_start = np.searchsorted(times_1m, np.datetime64(current_time))
            idx_end = np.searchsorted(times_1m, np.datetime64(next_time))
            
            if idx_end > idx_start:
                micro_candles = df_1m.iloc[idx_start:idx_end]
                self._process_micro_candles(micro_candles)
            
            # --- 2. ENTRADAS (Lógica Original sobre 5m/15m/4h) ---
            # Nota: Las entradas se evalúan tras procesar la acción de precio de la vela actual
            ctx_15m = df_15m.asof(current_time)
            ctx_4h = df_4h.asof(current_time)
            ctx_1d = df_1d.asof(current_time)
            
            if ctx_15m is not None:
                if self.brain.check_filters(ctx_15m):
                    if len(self.active_trades) < 4:
                        # Estrategia Intraday
                        if TrinityConfig.INTRA_ENABLED:
                            res = self.brain.check_intraday(row_5m, ctx_15m, ctx_4h)
                            if res: self._open_trade(res, "INTRADAY", row_5m)
                        
                        # Estrategia SMC
                        if TrinityConfig.SMC_ENABLED:
                            res = self.brain.check_smc(ctx_15m, ctx_1d)
                            if res: self._open_trade(res, "SMC", row_5m)
            
        self.reporter.save_report()

    def _process_micro_candles(self, candles):
        """Itera sobre las velas de 1m para chequear SL/TP con precisión"""
        for idx, row in candles.iterrows():
            # Actualizamos cada trade activo con el precio de este minuto
            for t in list(self.active_trades):
                self._manage_trade_1m_logic(t, row)

    def _manage_trade_1m_logic(self, t, row):
        """Lógica de salida de Trinity aplicada a una vela de 1m"""
        high = row['high']
        low = row['low']
        current_price = row['close']
        ts = row.name

        # A. ACTUALIZAR EXTREMOS (Para Trailing)
        if t['Side'] == 'LONG': t['Highest_Price'] = max(t['Highest_Price'], high)
        else: t['Lowest_Price'] = min(t['Lowest_Price'], low)
            
        # B. VERIFICAR STOP LOSS (Prioridad 1)
        sl_hit = False
        close_price = 0.0
        
        if t['Side'] == 'LONG':
            if low <= t['SL']: sl_hit = True; close_price = t['SL']
        else:
            if high >= t['SL']: sl_hit = True; close_price = t['SL']
            
        if sl_hit:
            pnl = (close_price - t['Entry_Price']) * t['Size'] if t['Side'] == 'LONG' else (t['Entry_Price'] - close_price) * t['Size']
            fees = (close_price * t['Size']) * TrinityConfig.FEE_RATE
            self.reporter.update_balance(pnl - fees)
            self.reporter.log_event(t['ID'], t['Strategy'], t['Side'], 'SL/TRAIL', close_price, t['Size'], ts)
            self.active_trades.remove(t)
            return

        # C. BREAK EVEN
        if not t['BE_Hit']:
            profit_pct = (high - t['Entry_Price']) / t['Entry_Price'] if t['Side'] == 'LONG' else (t['Entry_Price'] - low) / t['Entry_Price']
            if profit_pct >= TrinityConfig.BE_TRIGGER_PCT:
                if t['Side'] == 'LONG': t['SL'] = t['Entry_Price'] * (1 + TrinityConfig.BE_OFFSET_PCT)
                else: t['SL'] = t['Entry_Price'] * (1 - TrinityConfig.BE_OFFSET_PCT)
                t['BE_Hit'] = True

        # D. TAKE PROFIT 1
        if not t['TP1_Hit']:
            profit_pct = (high - t['Entry_Price']) / t['Entry_Price'] if t['Side'] == 'LONG' else (t['Entry_Price'] - low) / t['Entry_Price']
            if profit_pct >= TrinityConfig.TP1_TRIGGER_PCT:
                size_to_close = t['Size'] * TrinityConfig.TP1_SIZE_PCT
                price_tp = t['Entry_Price'] * (1 + TrinityConfig.TP1_TRIGGER_PCT) if t['Side'] == 'LONG' else t['Entry_Price'] * (1 - TrinityConfig.TP1_TRIGGER_PCT)
                
                pnl = (price_tp - t['Entry_Price']) * size_to_close if t['Side'] == 'LONG' else (t['Entry_Price'] - price_tp) * size_to_close
                fees = (price_tp * size_to_close) * TrinityConfig.FEE_RATE
                self.reporter.update_balance(pnl - fees)
                self.reporter.log_event(t['ID'], t['Strategy'], t['Side'], 'TP1', price_tp, size_to_close, ts)
                
                t['Size'] -= size_to_close
                t['TP1_Hit'] = True
                
                if t['Side'] == 'LONG': t['SL'] = max(t['SL'], current_price * (1 - TrinityConfig.TRAILING_DIST_PCT))
                else: t['SL'] = min(t['SL'], current_price * (1 + TrinityConfig.TRAILING_DIST_PCT))

        # E. TRAILING STOP
        if t['TP1_Hit']:
            if t['Side'] == 'LONG':
                potential_sl = t['Highest_Price'] * (1 - TrinityConfig.TRAILING_DIST_PCT)
                if potential_sl > t['SL']: t['SL'] = potential_sl
            else:
                potential_sl = t['Lowest_Price'] * (1 + TrinityConfig.TRAILING_DIST_PCT)
                if potential_sl < t['SL']: t['SL'] = potential_sl

    def _open_trade(self, signal, strat, row):
        price = row['close']
        sl_dist = abs(price - signal['SL'])
        sl_dist = max(sl_dist, price * TrinityConfig.MIN_SL_PCT)
        
        if signal['Side'] == 'LONG': sl_price = price - sl_dist
        else: sl_price = price + sl_dist
            
        size = (self.reporter.current_balance * TrinityConfig.RISK_PER_TRADE) / sl_dist
        max_size = (self.reporter.current_balance * TrinityConfig.MAX_LEVERAGE) / price
        size = min(size, max_size)
        
        self.trade_count += 1
        trade = {
            'ID': self.trade_count, 'Strategy': strat, 'Side': signal['Side'],
            'Entry_Price': price, 'Size': size, 'SL': sl_price,
            'TP1_Hit': False, 'BE_Hit': False,
            'Highest_Price': price if signal['Side'] == 'LONG' else price,
            'Lowest_Price': price if signal['Side'] == 'SHORT' else price
        }
        self.active_trades.append(trade)
        self.reporter.log_event(trade['ID'], strat, signal['Side'], 'ENTRY', price, size, row.name)

if __name__ == "__main__":
    SentinelSimulator().run()