# =============================================================================
# UBICACIÓN: tests/Simulador_Estrategia_Final.py
# DESCRIPCIÓN: Simulador V5 - Lógica de Entrada "Tríada" (Óptima/Sub/Cobertura)
# =============================================================================

import pandas as pd
import numpy as np
import os
import warnings

warnings.filterwarnings('ignore')

class ConfigSim:
    SYMBOL = "AAVEUSDT"
    CAPITAL_INICIAL = 1000.0
    LEVERAGE = 15 
    
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    DATA_FILE = os.path.join(BASE_DIR, "data", "historical", f"{SYMBOL}_1m.csv")
    
    # --- GESTIÓN DE RIESGO ---
    PCT_CAPITAL_PER_TRADE = 0.2
    
    # --- FILTROS DE ESTRUCTURA (MACRO) ---
    TOLERANCIA_ZONA_4H = 0.015 
    
    # --- FILTROS DE ENTRADA (MICRO) ---
    RSI_LONG = 30
    RSI_SHORT = 70
    
    # --- LOGICA DE ENTRADAS INTELIGENTES ---
    # Pendiente RSI (5 periodos)
    # > 0 Confirmado | <= 0 No Confirmado | < -2.0 Cuchillo (Cobertura)
    SLOPE_THRESHOLD_COVERAGE = 1.0 # Si la pendiente es contraria por mas de 1 punto -> Cobertura
    
    ENTRY_OFFSET = 0.005    # Desplazamiento 0.5% (Limit Order Sub-Optima)
    PENDING_TIMEOUT = 120   # Cancelar orden pendiente tras 2 horas
    
    # --- PARAMETROS DE COBERTURA ---
    COBERTURA_SIZE_PCT = 0.30  # 30% del tamaño normal
    COBERTURA_TP_DIST = 0.005  # Target igual al Offset (cerrar al tocar la Limit)
    
    # --- GESTIÓN DE TRADE PRINCIPAL ---
    SL_PCT = 0.020          # SL 2.0%
    BE_TRIGGER = 0.0075     # B/E al 0.75%
    
    TP1_DIST = 0.025       # TP1 1.25%
    TP1_QTY = 0.40          # Sacar 40%
    
    TP2_DIST = 0.0500       # TP2 2.00%
    TP2_QTY = 0.30          # Sacar 30%
    
    TRAILING_DIST = 0.012  # Runner Trailing 0.75%

# =============================================================================
# 1. ESCÁNER DE ZONAS (4H)
# =============================================================================
class ZoneScanner:
    def __init__(self, df_4h):
        self.df = df_4h.copy()
        
    def precompute(self):
        window = 3
        self.df['max_roll'] = self.df['high'].rolling(window=window*2+1, center=True).max()
        self.df['min_roll'] = self.df['low'].rolling(window=window*2+1, center=True).min()
        self.df['is_resistance'] = (self.df['high'] == self.df['max_roll'])
        self.df['is_support'] = (self.df['low'] == self.df['min_roll'])
        self.df.drop(columns=['max_roll', 'min_roll'], inplace=True)
        print(f"   [4H Scanner] Zonas: {self.df['is_support'].sum()} Soportes, {self.df['is_resistance'].sum()} Resistencias")

    def check_zone_proximity(self, current_time, current_price):
        past_df = self.df.loc[:current_time].iloc[:-1]
        if past_df.empty: return 'NEUTRAL'
        
        supports = past_df[past_df['is_support']]['low'].tail(5).values
        resistances = past_df[past_df['is_resistance']]['high'].tail(5).values
        
        for s in supports:
            if abs(current_price - s) / current_price < ConfigSim.TOLERANCIA_ZONA_4H: return 'ZONE_SUPPORT'
        for r in resistances:
            if abs(current_price - r) / current_price < ConfigSim.TOLERANCIA_ZONA_4H: return 'ZONE_RESISTANCE'
        return 'NEUTRAL'

# =============================================================================
# 2. MOTOR DE INDICADORES
# =============================================================================
def add_indicators(df):
    cols = [c.lower() for c in df.columns]
    if 'rsi' not in cols:
        delta = df['close'].diff()
        gain = (delta.where(delta > 0, 0)).rolling(14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
        rs = gain / loss.replace(0, 0.0001)
        df['rsi'] = 100 - (100 / (1 + rs))
        
    if 'rsi_slope' not in cols:
        df['rsi_slope'] = df['rsi'].diff(5) # Pendiente 5 periodos
        
    if 'ema_200' not in cols:
        df['ema_200'] = df['close'].ewm(span=200).mean()
    return df.dropna()

# =============================================================================
# 3. SIMULADOR INTELIGENTE V5
# =============================================================================
class SimuladorContexto:
    def __init__(self):
        print(f"🚀 Iniciando Simulador V5 (Tríada de Entrada): {ConfigSim.SYMBOL}")
        try:
            self.df_1m = pd.read_csv(ConfigSim.DATA_FILE)
            self._prep_data()
        except: 
            print("❌ Error Data. Verifica ruta."); exit()
        
        print("⏳ Procesando Jerarquía (4H, 1H, 15m)...")
        agg = {'open':'first', 'high':'max', 'low':'min', 'close':'last'}
        self.df_15m = add_indicators(self.df_1m.resample('15min', closed='right', label='right').agg(agg).dropna())
        self.df_1h = add_indicators(self.df_1m.resample('1h', closed='right', label='right').agg(agg).dropna())
        self.df_4h = self.df_1m.resample('4h', closed='right', label='right').agg(agg).dropna()
        
        self.scanner_4h = ZoneScanner(self.df_4h)
        self.scanner_4h.precompute()
        
        self.capital = ConfigSim.CAPITAL_INICIAL
        self.posicion = None
        self.historial = []
        self.pending_order = None # Solo una orden pendiente a la vez

    def _prep_data(self):
        df = self.df_1m
        df.columns = [c.lower().strip() for c in df.columns]
        if 'close' not in df.columns: df.columns = ['timestamp','open','high','low','close','volume'][:6]
        ts_col = 'timestamp' if 'timestamp' in df.columns else 'time'
        if df[ts_col].iloc[0] > 1000000000000: df[ts_col] = pd.to_datetime(df[ts_col], unit='ms')
        else: df[ts_col] = pd.to_datetime(df[ts_col])
        df.set_index(ts_col, inplace=True)
        for c in ['open','high','low','close']: df[c] = pd.to_numeric(df[c], errors='coerce')
        self.df_1m = df.dropna()

    def ejecutar(self):
        print("\n▶️ RUNNING...")
        for ts, row in self.df_1m.iterrows():
            # 1. GESTIONAR POSICION ACTIVA (Sea Main o Cobertura)
            if self.posicion: 
                self._check_exit_logic(ts, row)
            
            # 2. GESTIONAR ORDEN PENDIENTE (Puede coexistir con Cobertura)
            if self.pending_order:
                self._check_pending_fill(ts, row)
            
            # 3. BUSCAR ENTRADA (Solo si no hay Main Trade pendiente/activo)
            # Nota: Si estamos en Cobertura, técnicamente YA tenemos una pendiente (la Main Limit)
            # asi que pending_order no será None. Esto evita duplicar señales.
            if ts.minute % 15 == 0 and not self.posicion and not self.pending_order:
                self._check_signal(ts)
                
        self._reporte()

    def _check_signal(self, ts):
        if ts not in self.df_15m.index: return
        ts_4h = self.df_4h.index.asof(ts)
        ts_1h = self.df_1h.index.asof(ts)
        if pd.isna(ts_4h) or pd.isna(ts_1h): return
        
        # Filtros Contexto
        zone = self.scanner_4h.check_zone_proximity(ts_4h, self.df_15m.loc[ts]['close'])
        if zone == 'NEUTRAL': return
        trend_bullish = self.df_1h.loc[ts_1h]['close'] > self.df_1h.loc[ts_1h]['ema_200']
        
        row_15m = self.df_15m.loc[ts]
        rsi = row_15m['rsi']
        slope = row_15m.get('rsi_slope', 0)
        
        signal = None
        mode = 'OPTIMAL' # OPTIMAL, SUB_OPTIMAL, COVERAGE
        
        cfg = ConfigSim
        
        # --- LÓGICA DE SEÑAL & MODO ---
        if zone == 'ZONE_SUPPORT' and trend_bullish and rsi < ConfigSim.RSI_LONG:
            signal = 'LONG'
            if slope > 0: mode = 'OPTIMAL'
            elif slope < -cfg.SLOPE_THRESHOLD_COVERAGE: mode = 'COVERAGE'
            else: mode = 'SUB_OPTIMAL' # 0 >= slope >= -1 (Debil/Plano)
            
        elif zone == 'ZONE_RESISTANCE' and not trend_bullish and rsi > ConfigSim.RSI_SHORT:
            signal = 'SHORT'
            if slope < 0: mode = 'OPTIMAL'
            elif slope > cfg.SLOPE_THRESHOLD_COVERAGE: mode = 'COVERAGE'
            else: mode = 'SUB_OPTIMAL'
            
        if signal:
            self._execute_entry_strategy(signal, mode, ts, row_15m['close'])

    def _execute_entry_strategy(self, signal, mode, ts, current_price):
        cfg = ConfigSim
        
        # CASO 1: OPTIMA -> MERCADO 100%
        if mode == 'OPTIMAL':
            self._open_position(signal, current_price, ts, "MAIN_OPTIMAL", 1.0)
            
        # CASO 2: SUB-OPTIMA -> LIMIT ORDER (Esperar mejor precio)
        elif mode == 'SUB_OPTIMAL':
            self._create_pending_order(signal, current_price, ts, "LIMIT_SUB_OPT")
            
        # CASO 3: COBERTURA -> LIMIT ORDER + MARKET CONTRA (Híbrido)
        elif mode == 'COVERAGE':
            # A. Crear la Limit (Trampa para el Main Trade)
            target_limit_price = self._create_pending_order(signal, current_price, ts, "LIMIT_FROM_COVERAGE")
            
            # B. Abrir Cobertura (Trade opuesto para ganar la caída)
            contra_side = 'SHORT' if signal == 'LONG' else 'LONG'
            # Target de la cobertura es el precio de la Limit Main
            # SL de la cobertura... ajustado.
            
            self._open_position(contra_side, current_price, ts, "COVERAGE_HEDGE", cfg.COBERTURA_SIZE_PCT)
            # Ajustar TP de cobertura al nivel de la Limit
            self.posicion['custom_tp'] = target_limit_price

    def _create_pending_order(self, side, current_price, ts, tag):
        cfg = ConfigSim
        if side == 'LONG': target = current_price * (1 - cfg.ENTRY_OFFSET)
        else: target = current_price * (1 + cfg.ENTRY_OFFSET)
        
        self.pending_order = {
            'side': side, 'price': target, 'created_at': ts,
            'expires_at': ts + pd.Timedelta(minutes=cfg.PENDING_TIMEOUT),
            'tag': tag
        }
        return target

    def _check_pending_fill(self, ts, row):
        order = self.pending_order
        if ts > order['expires_at']:
            self.pending_order = None # Expiró
            # Si teníamos cobertura, ¿la cerramos? No necesariamente, la dejamos correr o SL.
            return
            
        filled = False
        if order['side'] == 'LONG':
            if row['low'] <= order['price']: filled = True
        else:
            if row['high'] >= order['price']: filled = True
            
        if filled:
            # TRANSICIÓN CRÍTICA:
            # Si tenemos una posición de COBERTURA abierta, la cerramos YA (Take Profit)
            # y abrimos la posición PRINCIPAL.
            if self.posicion and self.posicion['tag'] == 'COVERAGE_HEDGE':
                self._close_full(ts, order['price'], "COVERAGE_TP_SWAP")
            
            # Abrir Main Trade
            self._open_position(order['side'], order['price'], ts, "MAIN_FILLED", 1.0)
            self.pending_order = None

    def _open_position(self, side, price, time, tag, size_multiplier):
        cfg = ConfigSim
        if side == 'LONG': sl = price * (1 - cfg.SL_PCT)
        else: sl = price * (1 + cfg.SL_PCT)
            
        self.posicion = {
            'side': side, 'entry_price': price, 'entry_time': time,
            'sl': sl, 'tag': tag,
            'size_pct': size_multiplier, # 1.0 o 0.30
            'tp1_hit': False, 'tp2_hit': False, 'be_active': False,
            'highest_price': price, 'lowest_price': price,
            'initial_size_usd': self.capital * cfg.PCT_CAPITAL_PER_TRADE * cfg.LEVERAGE * size_multiplier,
            'realized_pnl': 0.0,
            'custom_tp': None # Para cobertura
        }

    def _check_exit_logic(self, ts, row):
        pos = self.posicion
        cfg = ConfigSim
        current_price = row['close']
        h, l = row['high'], row['low']
        
        # --- LOGICA ESPECIAL COBERTURA ---
        if pos['tag'] == 'COVERAGE_HEDGE':
            # Solo tiene TP (Swap) y SL estandar
            sl_hit = (pos['side']=='LONG' and l <= pos['sl']) or (pos['side']=='SHORT' and h >= pos['sl'])
            if sl_hit: self._close_full(ts, pos['sl'], 'COVERAGE_SL'); return
            return # El TP se maneja en _check_pending_fill (Swap)

        # --- LOGICA MAIN TRADE ---
        # 1. Update Extremos
        if pos['side'] == 'LONG':
            pos['highest_price'] = max(pos['highest_price'], h)
            max_dist = (pos['highest_price'] - pos['entry_price']) / pos['entry_price']
        else:
            pos['lowest_price'] = min(pos['lowest_price'], l)
            max_dist = (pos['entry_price'] - pos['lowest_price']) / pos['entry_price']

        # 2. SL
        sl_hit = (pos['side']=='LONG' and l <= pos['sl']) or (pos['side']=='SHORT' and h >= pos['sl'])
        if sl_hit: self._close_full(ts, pos['sl'], 'SL_HIT'); return

        # 3. Gestión Dinámica
        if not pos['be_active'] and max_dist >= cfg.BE_TRIGGER:
            pos['be_active'] = True; pos['sl'] = pos['entry_price']

        if not pos['tp1_hit'] and max_dist >= cfg.TP1_DIST:
            self._partial_close(ts, cfg.TP1_QTY, "TP1"); pos['tp1_hit'] = True
            
        if not pos['tp2_hit'] and max_dist >= cfg.TP2_DIST:
            self._partial_close(ts, cfg.TP2_QTY, "TP2"); pos['tp2_hit'] = True
            # SL a TP1
            if pos['side']=='LONG': pos['sl'] = max(pos['sl'], pos['entry_price']*(1+cfg.TP1_DIST))
            else: pos['sl'] = min(pos['sl'], pos['entry_price']*(1-cfg.TP1_DIST))

        # Runner Trailing
        if pos['be_active']:
            if pos['side'] == 'LONG':
                new_sl = pos['highest_price'] * (1 - cfg.TRAILING_DIST)
                if new_sl > pos['sl']: pos['sl'] = new_sl
            else:
                new_sl = pos['lowest_price'] * (1 + cfg.TRAILING_DIST)
                if new_sl < pos['sl']: pos['sl'] = new_sl

    def _partial_close(self, ts, pct, reason):
        pos = self.posicion
        usd = pos['initial_size_usd'] * pct
        dist = ConfigSim.TP1_DIST if reason == "TP1" else ConfigSim.TP2_DIST
        pnl = usd * dist
        pos['realized_pnl'] += pnl; self.capital += pnl; pos['size_pct'] -= pct
        self.historial.append({'type':'PARTIAL', 'time':ts, 'reason':reason, 'pnl':pnl})

    def _close_full(self, ts, price, reason):
        pos = self.posicion
        rem_usd = pos['initial_size_usd'] * pos['size_pct']
        pct = (price - pos['entry_price'])/pos['entry_price'] if pos['side']=='LONG' else (pos['entry_price']-price)/pos['entry_price']
        pnl = rem_usd * pct
        self.capital += pnl
        self.historial.append({'type':'CLOSE', 'time':ts, 'reason':reason, 'pnl':pnl, 'total_trade': pos['realized_pnl']+pnl, 'tag':pos['tag']})
        self.posicion = None

    def _reporte(self):
        if not self.historial: print("⚠️ Sin operaciones."); return
        df = pd.DataFrame(self.historial)
        print(f"\n💰 CAPITAL FINAL: ${self.capital:,.2f}")
        print(f"📈 PnL Total: ${df[df['type'].isin(['CLOSE','PARTIAL'])]['pnl'].sum():,.2f}")
        df.to_csv(os.path.join(os.path.dirname(__file__), "Reporte_Estrategia_V5.csv"), index=False)

if __name__ == "__main__":
    SimuladorContexto().ejecutar()