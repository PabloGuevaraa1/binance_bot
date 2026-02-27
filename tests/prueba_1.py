# =============================================================================
# NOMBRE: Ecosystem_Triad_Sim_Ultimate_V6.py
# DESCRIPCIÓN: Estrategia Macro (4H/1D) + Táctica (15m) + Ejecución Micro (1m)
# =============================================================================

import pandas as pd
import numpy as np
import sys
import os
from datetime import datetime, timedelta

# --- 1. CONFIGURACIÓN DE ENTORNO ---
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(current_dir)
tools_path = os.path.join(project_root, 'tools')
sys.path.append(tools_path)

# Importaciones con manejo de errores
try:
    from StructureScanner_2 import StructureScanner
    from Reporter import TradingReporter
    print("✅ Sistema: Librerías base cargadas.")
except ImportError:
    print("⚠️ MOCKS ACTIVADOS (Faltan librerías).")
    class StructureScanner:
        def __init__(self, df): pass
        def precompute(self): pass
        def get_fibonacci_context(self, idx): return {'fibs': {'0.236': 0}}
    class TradingReporter:
        def __init__(self, name, initial_capital): 
            self.trades = []; self.initial_capital = initial_capital; self.name = name
        def add_trade(self, trade): self.trades.append(trade)
        def generate_report(self): pass

# =============================================================================
# 2. CONFIGURACIÓN DEL SISTEMA
# =============================================================================

class EcoConfig:
    INITIAL_CAPITAL = 1000.0
    
    # Rutas de Archivos (Ajuste según su carpeta real data/historical)
    FILE_1D = "AAVEUSDT_1d.csv"
    FILE_4H = "AAVEUSDT_4h.csv"
    FILE_1H = "AAVEUSDT_1h.csv"
    FILE_15M = "AAVEUSDT_15m.csv"
    FILE_1M = "AAVEUSDT_1m.csv"
    
    # Gestión de Riesgo GAMMA
    MAX_RISK_GAMMA = 2
    PCT_CAPITAL_PER_TRADE = 0.08  # 5% riesgo por trade
    LEVERAGE = 20
    
    # Parámetros Estrategia
    G_RSI_PERIOD = 14
    G_FILTRO_DIST_FIBO_MAX = 0.008
    G_SL_NORMAL = 0.020   # 2% SL
    G_SL_HEDGE = 0.015    
    G_TP_1 = 0.035; G_TP_1_QTY = 0.50     
    G_TP_2 = 0.045; G_TP_2_QTY = 0.20     
    G_BE_ACTIVATION = 0.015; G_TRAILING_DIST = 0.01

class ShadowConfig:
    INITIAL_CAPITAL = 1000.0
    MAX_SLOTS = 5
    CASHFLOW_TARGET_PCT = 0.80
    HARD_STOP_EQUITY_PCT = 0.15 # ¡NUEVO! Cierra todo si pierde 15% del capital

# =============================================================================
# 3. MOTORES LÓGICOS (Con Filtros Macro Recuperados)
# =============================================================================

class EcosystemEngine:
    def __init__(self, df_1h, df_4h, df_1d):
        self.current_capital = EcoConfig.INITIAL_CAPITAL
        self.risk_manager = {'active_trades': []}
        self.reporter = TradingReporter("Ecosystem_Triad_Component", initial_capital=EcoConfig.INITIAL_CAPITAL)
        
        # Escáneres Estructurales
        try:
            self.scanner_1h = StructureScanner(df_1h)
            self.scanner_1h.precompute()
            # Podríamos agregar scanner 4h si la librería lo soporta
        except: self.scanner_1h = None
            
        self.df_1h = df_1h
        self.df_4h = df_4h # Data Macro disponible
        self.df_1d = df_1d

    # --- EJECUCIÓN MICRO (1m) ---
    def check_exits(self, current_price, high, low, timestamp):
        for trade in list(self.risk_manager['active_trades']):
            # SL Check
            sl_hit = False
            if trade['Side'] == 'LONG' and low <= trade['SL']: sl_hit = True
            elif trade['Side'] == 'SHORT' and high >= trade['SL']: sl_hit = True
            
            if sl_hit:
                self._close_partial(trade, trade['Rem_Qty'], trade['SL'], timestamp, 'SL_HIT')
                if trade['status'] == 'CLOSED': self.risk_manager['active_trades'].remove(trade)
                continue

            # TP1 Check
            if not trade['tp1_hit']:
                tp_triggered = (trade['Side']=='LONG' and high >= trade['TP1_Price']) or \
                               (trade['Side']=='SHORT' and low <= trade['TP1_Price'])
                if tp_triggered:
                    qty = min(trade['Initial_Qty'] * EcoConfig.G_TP_1_QTY, trade['Rem_Qty'])
                    self._close_partial(trade, qty, trade['TP1_Price'], timestamp, 'TP1_HIT')
                    trade['tp1_hit'] = True
                    # Trailing Activation
                    dist = EcoConfig.G_TRAILING_DIST
                    trade['SL'] = current_price * (1 - dist) if trade['Side']=='LONG' else current_price * (1 + dist)

    # --- ESTRATEGIA (15m + Filtros Macro) ---
    def process_candle(self, row_15m, i, full_df_15m):
        ts = row_15m.name
        
        # 1. Gestión Soft (Trailing)
        for trade in list(self.risk_manager['active_trades']):
            self._manage_trailing_logic(trade, row_15m)
            
        # 2. Análisis de Entrada
        self._check_gamma_entry(row_15m, ts)

    def _check_gamma_entry(self, row, ts):
        # A. Datos Técnicos 15m
        macd = row.get('macd_hist', 0)
        rsi = row.get('rsi', 50)
        
        # B. Filtro Estructural 1H (Distancia a Fibo)
        dist_1h = self.get_dist(ts, self.scanner_1h, self.df_1h)
        
        # C. FILTRO MACRO (4H/1D) - ¡RECUPERADO!
        # Buscamos la vela de 4H correspondiente a este momento
        trend_filter = 'NEUTRAL'
        try:
            # Truco: Buscamos la última vela cerrada de 4H antes de 'ts'
            idx_4h = self.df_4h.index.get_indexer([ts], method='pad')[0]
            if idx_4h != -1:
                row_4h = self.df_4h.iloc[idx_4h]
                # Ejemplo de Filtro: Solo operar LONG si 4H está sobre EMA 50
                if row_4h['close'] > row_4h.get('ema_50', 0): trend_filter = 'BULLISH'
                elif row_4h['close'] < row_4h.get('ema_50', 999999): trend_filter = 'BEARISH'
        except: pass

        # D. Lógica de Señal Combinada
        signal = None; mode = None
        
        # Solo entra en LONG si RSI está bajo Y la tendencia 4H acompaña (o es neutral)
        if rsi < 30 and dist_1h < EcoConfig.G_FILTRO_DIST_FIBO_MAX:
            if trend_filter in ['BULLISH', 'NEUTRAL']: # Filtro aplicado
                signal = 'LONG'; mode = 'GAMMA_NORMAL'
                
        # Solo entra en SHORT si RSI está alto Y la tendencia 4H acompaña
        elif rsi > 70 and dist_1h < EcoConfig.G_FILTRO_DIST_FIBO_MAX:
            if trend_filter in ['BEARISH', 'NEUTRAL']: # Filtro aplicado
                signal = 'SHORT'; mode = 'GAMMA_NORMAL'
            
        if signal: self._execute_entry(ts, row['close'], signal, mode, 'GAMMA')

    def _execute_entry(self, ts, price, side, mode, strat):
        if len(self.risk_manager['active_trades']) >= EcoConfig.MAX_RISK_GAMMA: return
        
        margin = self.current_capital * EcoConfig.PCT_CAPITAL_PER_TRADE
        qty = (margin * EcoConfig.LEVERAGE) / price
        
        trade = {
            'Trade_ID': f"ECO_{ts.strftime('%d%H%M')}", 'Strategy': strat, 'Side': side,
            'Entry_Time': ts, 'Entry_Price': price, 'status': 'OPEN', 
            'Rem_Qty': qty, 'Initial_Qty': qty, 'tp1_hit': False, 
            'Max_Adverse_Price': price, 'Max_Favorable_Price': price
        }
        
        sl_pct = EcoConfig.G_SL_NORMAL
        if side == 'LONG':
            trade['SL'] = price * (1 - sl_pct)
            trade['TP1_Price'] = price * (1 + EcoConfig.G_TP_1)
        else:
            trade['SL'] = price * (1 + sl_pct)
            trade['TP1_Price'] = price * (1 - EcoConfig.G_TP_1)
            
        self.risk_manager['active_trades'].append(trade)

    def _close_partial(self, trade, qty, price, time, reason):
        pnl_usd = (price - trade['Entry_Price']) * qty
        if trade['Side'] == 'SHORT': pnl_usd *= -1
        self.current_capital += pnl_usd
        
        trade_rec = trade.copy()
        trade_rec.update({'Exit_Price': price, 'Exit_Time': time, 'Exit_Reason': reason, 
                          'PnL_Pct': pnl_usd / (trade['Entry_Price']*qty), 'Capital_After': self.current_capital})
        self.reporter.add_trade(trade_rec)
        
        trade['Rem_Qty'] -= qty
        if trade['Rem_Qty'] <= 0.0001: trade['status'] = 'CLOSED'

    def _manage_trailing_logic(self, trade, row):
        # Lógica simplificada de BE y Trailing
        curr = row['close']
        profit = (curr - trade['Entry_Price'])/trade['Entry_Price'] if trade['Side']=='LONG' else (trade['Entry_Price']-curr)/trade['Entry_Price']
        if not trade['tp1_hit'] and profit > EcoConfig.G_BE_ACTIVATION:
             trade['SL'] = trade['Entry_Price'] # Mover a BE

    def get_dist(self, ts, scanner, df):
        if scanner is None: return 0.005
        try:
            idx = df.index.get_indexer([ts], method='pad')[0]
            if idx == -1: return 999
            ctx = scanner.get_fibonacci_context(idx)
            return min([abs(df.iloc[idx]['close']-l)/df.iloc[idx]['close'] for l in ctx['fibs'].values()]) if ctx else 999
        except: return 999

# Shadow Engine con HARD STOP (Para evitar quiebra)
class ShadowEngine:
    def __init__(self):
        self.current_capital = ShadowConfig.INITIAL_CAPITAL
        self.positions = {'LONG': [], 'SHORT': []}
        self.reporter = TradingReporter("Shadow_Triad_Component", initial_capital=ShadowConfig.INITIAL_CAPITAL)
        self.is_blown_up = False

    def check_exits(self, price, high, low, timestamp):
        if self.is_blown_up: return
        # Aquí podrías chequear TP de Shadow en 1m
        pass

    def process_candle(self, row):
        if self.is_blown_up: return
        
        # CHECK DE SEGURIDAD (EQUITY PROTECTION)
        floating_pnl = self._calculate_floating_pnl(row['close'])
        equity = self.current_capital + floating_pnl
        
        if equity < (ShadowConfig.INITIAL_CAPITAL * (1 - ShadowConfig.HARD_STOP_EQUITY_PCT)):
            print(f"🚨 SHADOW HARD STOP ACTIVADO en {row.name}. Equity: {equity:.2f}. Cerrando todo.")
            self._close_all(row['close'], row.name)
            self.is_blown_up = True
            return

        # Lógica de entrada simple (Grid)
        price = row['close']
        if row['high'] > row['bb_upper'] and len(self.positions['SHORT']) < ShadowConfig.MAX_SLOTS:
             self._open_pos('SHORT', price, row.name)
        if row['low'] < row['bb_lower'] and len(self.positions['LONG']) < ShadowConfig.MAX_SLOTS:
             self._open_pos('LONG', price, row.name)
             
    def _open_pos(self, side, price, time):
        qty = (self.current_capital / 10) / price # Tamaño fijo pequeño
        self.positions[side].append({'side': side, 'entry_price': price, 'qty': qty, 'id': f"SH_{time}"})

    def _calculate_floating_pnl(self, current_price):
        pnl = 0
        for p in self.positions['LONG']: pnl += (current_price - p['entry_price']) * p['qty']
        for p in self.positions['SHORT']: pnl += (p['entry_price'] - current_price) * p['qty']
        return pnl

    def _close_all(self, price, time):
        for side in ['LONG', 'SHORT']:
            for p in self.positions[side]:
                pnl = (price - p['entry_price']) * p['qty'] if side=='LONG' else (p['entry_price'] - price) * p['qty']
                self.current_capital += pnl
                self.reporter.add_trade({'Trade_ID': p['id'], 'Strategy': 'SHADOW_STOP', 'PnL_Pct': -0.15, 'Capital_After': self.current_capital})
            self.positions[side] = []

# =============================================================================
# 4. ORQUESTADOR (CARGA DE TODOS LOS DATOS)
# =============================================================================

class Ecosystem_Simulator:
    def __init__(self):
        self.data_path = os.path.join(project_root, 'data', 'historical')
        self.load_all_data()
        # Pasamos data macro al motor
        self.eco_engine = EcosystemEngine(self.df_1h, self.df_4h, self.df_1d) 
        self.shadow_engine = ShadowEngine()

    def load_all_data(self):
        print("\n--- CARGANDO SET COMPLETO DE DATOS (1m a 1D) ---")
        self.df_1m = self._load(EcoConfig.FILE_1M, '1m')
        self.df_15m = self._load(EcoConfig.FILE_15M, '15m')
        self.df_1h = self._load(EcoConfig.FILE_1H, '1h')
        self.df_4h = self._load(EcoConfig.FILE_4H, '4h') # ¡Importante!
        self.df_1d = self._load(EcoConfig.FILE_1D, '1d') # ¡Importante!
        
        # Pre-calculo indicadores básicos para el ejemplo
        for df in [self.df_15m, self.df_4h]:
            if df is not None:
                df['ema_50'] = df['close'].ewm(span=50).mean() # Para filtro de tendencia
                # BB, RSI... (añadir lógica completa aquí si es necesario)
                sma = df['close'].rolling(20).mean(); std = df['close'].rolling(20).std()
                df['bb_upper'] = sma + (std*2); df['bb_lower'] = sma - (std*2)
                
    def _load(self, fname, tag):
        path = os.path.join(self.data_path, fname)
        if not os.path.exists(path): 
            print(f"❌ Falta {tag}: {path}"); return None
        df = pd.read_csv(path)
        if 'timestamp' in df.columns:
            # Fix timestamps ms
            try: df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
            except: df['timestamp'] = pd.to_datetime(df['timestamp'])
            df = df.set_index('timestamp').sort_index()
        print(f"✅ {tag.upper()}: {len(df)} velas.")
        return df

    def run_simulation(self):
        print("\n🚀 EJECUTANDO SIMULACIÓN INTEGRAL (V6.0)...")
        if self.df_15m is None: return

        for current_time, row_15m in self.df_15m.iterrows():
            next_time = current_time + timedelta(minutes=15)
            
            # FASE 1: MICRO (1m)
            if self.df_1m is not None:
                try:
                    # Slicing optimizado
                    chunk = self.df_1m.loc[current_time : next_time - timedelta(seconds=1)]
                    for ts, row in chunk.iterrows():
                        self.eco_engine.check_exits(row['close'], row['high'], row['low'], ts)
                        self.shadow_engine.check_exits(row['close'], row['high'], row['low'], ts)
                except: pass
            
            # FASE 2: ESTRATEGIA (15m)
            self.eco_engine.process_candle(row_15m, 0, self.df_15m)
            self.shadow_engine.process_candle(row_15m)

        print("\n🏁 FINALIZADO. Generando Reportes...")
        self.eco_engine.reporter.generate_report()
        self.shadow_engine.reporter.generate_report()

if __name__ == "__main__":
    sim = Ecosystem_Simulator()
    sim.run_simulation()