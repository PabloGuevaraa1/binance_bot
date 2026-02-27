# =============================================================================
# NOMBRE: Sentinel_Pro_Ultimate_Sim_Hedge.py
# DESCRIPCIÓN: VERSIÓN HEDGE + LEVERAGE REDUCTION
#              - Sin Cool-down.
#              - Apalancamiento dinámico según ganancias.
#              - Cobertura Straddle (Long+Short) tras pérdida Gamma.
# =============================================================================

import pandas as pd
import numpy as np
import os
import sys
from datetime import datetime, timedelta

# =============================================================================
# 1. CONFIGURACIÓN
# =============================================================================

class MasterConfig:
    SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
    PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
    DATA_PATH = os.path.join(PROJECT_ROOT, "data", "historical")
    ASSET = "AAVEUSDT"
    
    INITIAL_CAPITAL = 10000.0
    FEE_RATE = 0.0004
    
    # --- GESTIÓN DE RIESGO ---
    RISK_PER_TRADE = 0.02
    MAX_RISK_USD = 5000.0      # Mantenemos el techo para estabilidad
    MAX_ACTIVE_TRADES = 10     # Aumentamos cupo para permitir los Hedges
    
    # --- APALANCAMIENTO DINÁMICO ---
    BASE_LEVERAGE = 10.0
    MIN_LEVERAGE = 4.0
    STEP_PROFIT = 10_000_000.0 # Cada 10M de ganancia
    STEP_REDUCTION = 2.0       # Bajar 2x
    
    # Trinity Params
    BE_TRIGGER_PCT = 0.015
    BE_OFFSET_PCT = 0.001
    TP1_TRIGGER_PCT = 0.035
    TP1_SIZE_PCT = 0.40
    TRAILING_DIST_PCT = 0.012
    
    # Strategy Params
    G_RSI_LONG = 30
    G_RSI_SHORT = 70
    S_HOUR_START = 7
    S_HOUR_END = 19

# =============================================================================
# 2. CLASES AUXILIARES (Mock)
# =============================================================================

try:
    sys.path.append(os.path.join(MasterConfig.PROJECT_ROOT, 'tools'))
    from StructureScanner_2 import StructureScanner
    print("✅ StructureScanner cargado.")
except ImportError:
    print("⚠️ Usando Mock de StructureScanner.")
    class StructureScanner:
        def __init__(self, df): pass
        def precompute(self): pass
        def get_fibonacci_context(self, idx): 
            return {'fibs': {'0.236': 0, '0.382': 0, '0.5': 0, '0.618': 0}}

# =============================================================================
# 3. GESTOR DE DATOS
# =============================================================================

class DataManager:
    def __init__(self):
        self.data = {}
        
    def load_all(self):
        print("⏳ Cargando datos multifrecuencia...")
        tf_list = ['1m', '5m', '15m', '1h', '4h', '1d']
        for tf in tf_list:
            path = os.path.join(MasterConfig.DATA_PATH, f"{MasterConfig.ASSET}_{tf}.csv")
            if os.path.exists(path):
                df = pd.read_csv(path)
                df.columns = [c.lower().strip() for c in df.columns]
                if 'timestamp' in df.columns:
                    try: df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
                    except: df['timestamp'] = pd.to_datetime(df['timestamp'])
                    df.set_index('timestamp', inplace=True)
                self._add_indicators(df)
                self.data[tf] = df.sort_index()
                print(f"   ✅ {tf.upper()}: {len(df)} registros.")
            else:
                self.data[tf] = pd.DataFrame()

    def _add_indicators(self, df):
        df['ema_21'] = df['close'].ewm(span=21).mean()
        df['ema_50'] = df['close'].ewm(span=50).mean()
        delta = df['close'].diff()
        gain = (delta.where(delta > 0, 0)).rolling(14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
        rs = gain / loss.replace(0, 0.001)
        df['rsi'] = 100 - (100 / (1 + rs))
        k = df['close'].ewm(span=12).mean()
        d = df['close'].ewm(span=26).mean()
        df['macd_hist'] = (k - d) - (k - d).ewm(span=9).mean()
        df['volatility_pct'] = (df['high'] - df['low']) / df['open']

# =============================================================================
# 4. CEREBRO UNIFICADO
# =============================================================================

class UnifiedBrain:
    def __init__(self, data_manager):
        self.dm = data_manager
        self.master_df = pd.DataFrame()
        self.scanner_1h = None
        if not self.dm.data['1h'].empty:
            self.scanner_1h = StructureScanner(self.dm.data['1h'])
            self.scanner_1h.precompute()
        self._align_data()

    def _align_data(self):
        print("⚡ Optimizando alineación de datos (Pre-Merge)...")
        df_5m = self.dm.data['5m'].copy()
        df_15m = self.dm.data['15m'][['close', 'open', 'rsi', 'ema_50', 'macd_hist']]
        self.master_df = pd.merge_asof(df_5m, df_15m, left_index=True, right_index=True, suffixes=('', '_15m'))
        df_1h = self.dm.data['1h'][['close', 'rsi']] 
        self.master_df = pd.merge_asof(self.master_df, df_1h, left_index=True, right_index=True, suffixes=('', '_1h'))
        df_4h = self.dm.data['4h'][['close', 'ema_50']]
        self.master_df = pd.merge_asof(self.master_df, df_4h, left_index=True, right_index=True, suffixes=('', '_4h'))
        df_1d = self.dm.data['1d'][['rsi']]
        self.master_df = pd.merge_asof(self.master_df, df_1d, left_index=True, right_index=True, suffixes=('', '_1d'))

    def get_signals_optimized(self, row, current_time):
        signals = []
        
        # --- ESTRATEGIA 1: GAMMA V4.6 ---
        if current_time.minute % 15 == 0:
            sig_gamma = self._check_gamma(row, current_time)
            if sig_gamma: signals.append(sig_gamma)

        # --- ESTRATEGIA 2: SENTINEL INTRADAY ---
        sig_intra = self._check_sentinel_intraday(row, current_time)
        if sig_intra: signals.append(sig_intra)
        
        # --- ESTRATEGIA 3: SENTINEL SMC ---
        if current_time.minute % 15 == 0:
            sig_smc = self._check_sentinel_smc(row)
            if sig_smc: signals.append(sig_smc)
            
        return signals

    def _check_gamma(self, row, ts):
        rsi_15m = row.get('rsi_15m', 50)
        if rsi_15m < MasterConfig.G_RSI_LONG:
             return {'Strategy': 'GAMMA', 'Side': 'LONG', 'Price': row['close'], 'SL_Dist': 0.02}
        elif rsi_15m > MasterConfig.G_RSI_SHORT:
             return {'Strategy': 'GAMMA', 'Side': 'SHORT', 'Price': row['close'], 'SL_Dist': 0.02}
        return None

    def _check_sentinel_intraday(self, row, ts):
        if not (MasterConfig.S_HOUR_START <= ts.hour <= MasterConfig.S_HOUR_END): return None
        c5 = row['close']; c15 = row.get('close_15m', 0); ema50_15 = row.get('ema_50_15m', 0)
        ema21_5 = row['ema_21']; rsi5 = row['rsi']
        if c15 > ema50_15 and c5 > ema21_5 and rsi5 < 70:
            return {'Strategy': 'INTRADAY', 'Side': 'LONG', 'Price': c5, 'SL_Dist': 0.01}
        elif c15 < ema50_15 and c5 < ema21_5 and rsi5 > 30:
            return {'Strategy': 'INTRADAY', 'Side': 'SHORT', 'Price': c5, 'SL_Dist': 0.01}
        return None

    def _check_sentinel_smc(self, row):
        rsi_1d = row.get('rsi_1d', 50); rsi_15m = row.get('rsi_15m', 50); c15 = row.get('close_15m', 0)
        if rsi_1d < 40 and rsi_15m < 30:
            return {'Strategy': 'SMC', 'Side': 'LONG', 'Price': c15, 'SL_Dist': 0.015}
        return None

# =============================================================================
# 5. MOTOR DE EJECUCIÓN (HEDGE + LEVERAGE)
# =============================================================================

class TrinityExecutionEngine:
    def __init__(self, initial_capital):
        self.capital = initial_capital
        self.active_trades = []
        self.history = []
        self.trade_id_counter = 0

    def _calculate_dynamic_leverage(self):
        profit = self.capital - MasterConfig.INITIAL_CAPITAL
        if profit <= 0: return MasterConfig.BASE_LEVERAGE
        
        reduction_steps = int(profit / MasterConfig.STEP_PROFIT)
        new_lev = MasterConfig.BASE_LEVERAGE - (reduction_steps * MasterConfig.STEP_REDUCTION)
        return max(new_lev, MasterConfig.MIN_LEVERAGE)

    def open_trade(self, signal, timestamp, force_hedging=False):
        if len(self.active_trades) >= MasterConfig.MAX_ACTIVE_TRADES: return
        self.trade_id_counter += 1
        
        price = signal['Price']
        sl_price = price * (1 - signal['SL_Dist']) if signal['Side'] == 'LONG' else price * (1 + signal['SL_Dist'])
        
        # 1. Calcular Riesgo
        raw_risk = self.capital * MasterConfig.RISK_PER_TRADE
        capped_risk = min(raw_risk, MasterConfig.MAX_RISK_USD)
        distance = abs(price - sl_price)
        size = capped_risk / distance
        
        # 2. Aplicar Apalancamiento Dinámico
        current_leverage = self._calculate_dynamic_leverage()
        max_pos_size = (self.capital * current_leverage) / price
        size = min(size, max_pos_size)
        
        tag = "HEDGE" if force_hedging else "NORMAL"
        
        trade = {
            'ID': f"{signal['Strategy'][0]}_{self.trade_id_counter}_{tag}",
            'Strategy': signal['Strategy'], 'Side': signal['Side'],
            'Entry_Time': timestamp, 'Entry_Price': price, 'Size': size, 'SL': sl_price,
            'TP1_Hit': False, 'BE_Hit': False, 'Highest_Price': price, 'Lowest_Price': price, 'Status': 'OPEN',
            'Tag': tag
        }
        self.active_trades.append(trade)

    def process_micro_candles(self, candles_1m):
        for idx, row in candles_1m.iterrows():
            ts = row.name
            high, low, close = row['high'], row['low'], row['close']
            for t in list(self.active_trades):
                if t['Side'] == 'LONG': t['Highest_Price'] = max(t['Highest_Price'], high)
                else: t['Lowest_Price'] = min(t['Lowest_Price'], low)
                
                # Check SL
                if (t['Side'] == 'LONG' and low <= t['SL']) or (t['Side'] == 'SHORT' and high >= t['SL']):
                    self._close_trade(t, t['SL'], ts, 'SL_HIT')
                    continue
                
                self._manage_dynamic(t, high, low, close, ts)

    def _manage_dynamic(self, t, high, low, close, ts):
        if not t['BE_Hit']:
            pnl = (high/t['Entry_Price'] - 1) if t['Side']=='LONG' else (1 - low/t['Entry_Price'])
            if pnl >= MasterConfig.BE_TRIGGER_PCT:
                if t['Side'] == 'LONG': t['SL'] = t['Entry_Price'] * (1 + MasterConfig.BE_OFFSET_PCT)
                else: t['SL'] = t['Entry_Price'] * (1 - MasterConfig.BE_OFFSET_PCT)
                t['BE_Hit'] = True
        
        if not t['TP1_Hit']:
            pnl = (high/t['Entry_Price'] - 1) if t['Side']=='LONG' else (1 - low/t['Entry_Price'])
            if pnl >= MasterConfig.TP1_TRIGGER_PCT:
                exec_px = t['Entry_Price'] * (1 + MasterConfig.TP1_TRIGGER_PCT) if t['Side']=='LONG' else t['Entry_Price'] * (1 - MasterConfig.TP1_TRIGGER_PCT)
                qty = t['Size'] * MasterConfig.TP1_SIZE_PCT
                self._realize_pnl(t, qty, exec_px, ts, 'TP1_PARTIAL')
                t['Size'] -= qty; t['TP1_Hit'] = True
                if t['Side'] == 'LONG': t['SL'] = max(t['SL'], close * (1 - MasterConfig.TRAILING_DIST_PCT))
                else: t['SL'] = min(t['SL'], close * (1 + MasterConfig.TRAILING_DIST_PCT))
        
        if t['TP1_Hit']:
            if t['Side'] == 'LONG':
                new_sl = t['Highest_Price'] * (1 - MasterConfig.TRAILING_DIST_PCT)
                if new_sl > t['SL']: t['SL'] = new_sl
            else:
                new_sl = t['Lowest_Price'] * (1 + MasterConfig.TRAILING_DIST_PCT)
                if new_sl < t['SL']: t['SL'] = new_sl

    def _close_trade(self, t, price, time, reason):
        self._realize_pnl(t, t['Size'], price, time, reason)
        self.active_trades.remove(t)

    def _realize_pnl(self, t, qty, price, time, reason):
        pnl_gross = (price - t['Entry_Price']) * qty if t['Side'] == 'LONG' else (t['Entry_Price'] - price) * qty
        fee = (price * qty) * MasterConfig.FEE_RATE
        net_pnl = pnl_gross - fee
        self.capital += net_pnl
        
        # --- LÓGICA DE COBERTURA (GAMMA STRADDLE) ---
        # Si Gamma pierde (y no era ya un hedge), abrimos 2 operaciones contrarias
        if t['Strategy'] == 'GAMMA' and net_pnl < 0 and t['Tag'] == 'NORMAL':
            # print(f"⚠️ GAMMA LOSS at {time}. Triggering HEDGE STRADDLE...")
            
            # Hedge LONG
            sig_long = {'Strategy': 'GAMMA', 'Side': 'LONG', 'Price': price, 'SL_Dist': 0.02}
            self.open_trade(sig_long, time, force_hedging=True)
            
            # Hedge SHORT
            sig_short = {'Strategy': 'GAMMA', 'Side': 'SHORT', 'Price': price, 'SL_Dist': 0.02}
            self.open_trade(sig_short, time, force_hedging=True)

        self.history.append({'Trade_ID': t['ID'], 'Strategy': t['Strategy'], 'Type': reason, 'Time': time, 'Price': price, 'Qty': qty, 'PnL': net_pnl, 'Balance': self.capital})

# =============================================================================
# 6. ORQUESTADOR
# =============================================================================

class SentinelUltimateSimulator:
    def __init__(self):
        print("🚀 INICIANDO SENTINEL HEDGE (LEVERAGE REDUCTION + STRADDLE)")
        self.dm = DataManager()
        self.dm.load_all()
        self.brain = UnifiedBrain(self.dm)
        self.executor = TrinityExecutionEngine(MasterConfig.INITIAL_CAPITAL)

    def run(self):
        if self.brain.master_df.empty or '1m' not in self.dm.data: return
        master = self.brain.master_df
        df_1m = self.dm.data['1m']
        times_1m = df_1m.index.values 
        
        print(f"⚡ Ejecutando Bucle Hedge ({len(master)} ciclos)...")
        
        for current_time, row in master.iterrows():
            next_time = current_time + timedelta(minutes=5)
            
            idx_start = np.searchsorted(times_1m, np.datetime64(current_time))
            idx_end = np.searchsorted(times_1m, np.datetime64(next_time))
            if idx_end > idx_start:
                micro_candles = df_1m.iloc[idx_start:idx_end]
                if not micro_candles.empty:
                    self.executor.process_micro_candles(micro_candles)
            
            signals = self.brain.get_signals_optimized(row, current_time)
            for sig in signals:
                self.executor.open_trade(sig, current_time)

        self._generate_report()

    def _generate_report(self):
        if not self.executor.history: return
        df = pd.DataFrame(self.executor.history)
        path = os.path.join(MasterConfig.PROJECT_ROOT, 'reports', f"SENTINEL_HEDGE_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        df.to_csv(path, index=False)
        
        roi = ((self.executor.capital - MasterConfig.INITIAL_CAPITAL)/MasterConfig.INITIAL_CAPITAL)*100
        print("\n" + "="*50)
        print(f"🏁 RESULTADOS HEDGE + LEV DYNAMICS")
        print(f"💰 Balance Final: ${self.executor.capital:,.2f}")
        print(f"📈 ROI: {roi:.2f}%")
        print(f"📉 Apalancamiento Final: {self.executor._calculate_dynamic_leverage()}x")
        print(f"💾 Reporte: {path}")
        print("="*50)

if __name__ == "__main__":
    sim = SentinelUltimateSimulator()
    sim.run()