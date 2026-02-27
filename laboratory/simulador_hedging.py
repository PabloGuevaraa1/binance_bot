# =============================================================================
# UBICACIÓN: laboratory/simulador_hedging.py
# DESCRIPCIÓN: SIMULADOR V13 - COMPOUNDING + REALISTIC MARGIN CHECK
# =============================================================================

import pandas as pd
import pandas_ta as ta
import numpy as np
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

class ConfigHedging:
    # --- 1. DATOS ---
    SYMBOL = "AAVEUSDT"
    CAPITAL_INICIAL = 5000.0
    
    # ⚠️ IMPORTANTE: El apalancamiento define cuánto "poder de compra" tienes.
    # Para abrir posiciones grandes con Stop Loss ajustado, necesitas apalancamiento.
    LEVERAGE = 25  # Subimos a 20x para permitir el Hedge de posiciones grandes
    COMISION_PCT = 0.0004
    
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    DATA_PATH = os.path.join(BASE_DIR, "data", "historical")

    # --- 2. GESTIÓN DE RIESGO (COMPOUNDING) ---
    # Ahora el riesgo es un PORCENTAJE del capital actual.
    # Ejemplo: 0.03 = Arriesgar el 3% de la cuenta en el Long y 3% en el Short.
    # Total riesgo inicial: 6% de la cuenta.
    RIESGO_PCT_POR_LADO = 0.03 
    
    # --- 3. GEOMETRÍA ---
    SL_DIST_PCT = 0.015       # 1.5% Distancia Stop Loss
    
    RR_TP1 = 2.50              # Cobra mitad
    RR_TP2 = 6.0              # Activa Trailing (Más ambicioso)
    RR_TP_MAX = 10.0          # Mechazo Killer
    
    TP1_QTY_PCT = 0.50        
    
    # --- 4. TRAMPA DINÁMICA ---
    PRECIO_STEP = 0.02
    SL_STEP     = 0.03
    
    # --- 5. GATILLO ---
    FILTRO_ADX_MIN = 30 

class HedgingSimulator:
    def __init__(self):
        self.cfg = ConfigHedging
        self.capital = self.cfg.CAPITAL_INICIAL
        self.trades_history = []
        self.pos_long = None
        self.pos_short = None
        self.df_1m_raw = None
        
        print(f"⚔️ INICIANDO SIMULADOR V13 (INTERÉS COMPUESTO)")
        print(f"💰 Capital Inicial: ${self.capital} | Apalancamiento: {self.cfg.LEVERAGE}x")
        print(f"🎲 Riesgo Dinámico: {self.cfg.RIESGO_PCT_POR_LADO*100}% del balance por operación")
    
    def cargar_datos(self):
        file = os.path.join(self.cfg.DATA_PATH, f"{self.cfg.SYMBOL}_1m.csv")
        if not os.path.exists(file): return None
        print("⏳ Procesando datos...")
        df = pd.read_csv(file)
        df['datetime'] = pd.to_datetime(df['timestamp'], unit='ms')
        df.set_index('datetime', inplace=True)
        self.df_1m_raw = df.copy() 
        
        df_1h = df.resample('1h').agg({'open':'first', 'high':'max', 'low':'min', 'close':'last', 'volume':'sum'}).dropna()
        df_1h.ta.adx(length=14, append=True)
        
        df_15m = df.resample('15min').agg({'open':'first', 'high':'max', 'low':'min', 'close':'last', 'volume':'sum'}).dropna()
        df_15m['adx_1h'] = df_1h['ADX_14'].reindex(df_15m.index, method='ffill')
        
        return df_15m.dropna()

    def ejecutar(self):
        df = self.cargar_datos()
        if df is None: return

        print(f"⚡ Simulando Crecimiento Exponencial...")
        
        for ts_15m, row in df.iterrows():
            hay_actividad = (self.pos_long is not None) or (self.pos_short is not None)
            
            if hay_actividad:
                self._micro_gestion_dual(ts_15m)
                continue 
            
            if row.get('adx_1h', 0) > self.cfg.FILTRO_ADX_MIN:
                self._abrir_hedge(ts_15m, row['close'])

        self._generar_reporte()

    def _abrir_hedge(self, ts, price):
        # 1. CÁLCULO DE TAMAÑO BASADO EN RIESGO DINÁMICO
        # ¿Cuánto dinero quiero arriesgar hoy? (Ej. 3% de $1000 = $30)
        riesgo_usd = self.capital * self.cfg.RIESGO_PCT_POR_LADO
        
        # Distancia al Stop (Ej. 1.5%)
        sl_dist_price = price * self.cfg.SL_DIST_PCT
        
        # Tamaño de Posición (Notional Value) = Riesgo / Distancia
        # Ej. $30 / 0.015 = $2,000 USD de posición
        position_size_usd = riesgo_usd / self.cfg.SL_DIST_PCT
        
        # Cantidad de Monedas (Contracts)
        qty = position_size_usd / price
        
        # 2. VERIFICACIÓN DE MARGEN (REALISMO)
        # Margen requerido por lado = Tamaño / Leverage
        margin_required_side = position_size_usd / self.cfg.LEVERAGE
        total_margin_needed = margin_required_side * 2 # Long + Short
        
        # Dejamos un buffer del 5% libre para no ser liquidados por volatilidad instantánea
        available_equity = self.capital * 0.95
        
        if total_margin_needed > available_equity:
            # Opción A: No operar
            # print(f"⚠️ Margen Insuficiente. Req: ${total_margin_needed:.0f} | Disp: ${available_equity:.0f}")
            # return 
            
            # Opción B: Ajustar tamaño al máximo posible (Downsizing)
            ratio = available_equity / total_margin_needed
            qty = qty * ratio
            # Recalcular riesgo real asumido (será menor al deseado)
            # print(f"⚠️ Ajuste de Margen: Reduciendo tamaño al {ratio*100:.1f}%")

        # Configurar LONG
        risk_share = sl_dist_price
        self.pos_long = {
            'id': f"L_{ts}", 'side': 'LONG', 'entry_price': price, 'qty': qty,
            'sl': price - sl_dist_price,
            'tp1': price + (sl_dist_price * self.cfg.RR_TP1),
            'tp2': price + (sl_dist_price * self.cfg.RR_TP2),
            'tp_max': price + (sl_dist_price * self.cfg.RR_TP_MAX),
            'tp1_hit': False, 'trailing_active': False, 'peak_price': price, 'accumulated_pnl': 0.0,
            'shield_activated': False
        }
        
        # Configurar SHORT
        self.pos_short = {
            'id': f"S_{ts}", 'side': 'SHORT', 'entry_price': price, 'qty': qty,
            'sl': price + sl_dist_price,
            'tp1': price - (sl_dist_price * self.cfg.RR_TP1),
            'tp2': price - (sl_dist_price * self.cfg.RR_TP2),
            'tp_max': price - (sl_dist_price * self.cfg.RR_TP_MAX),
            'tp1_hit': False, 'trailing_active': False, 'peak_price': price, 'accumulated_pnl': 0.0,
            'shield_activated': False
        }

    def _micro_gestion_dual(self, ts_inicio):
        ts_fin = ts_inicio + pd.Timedelta(minutes=15)
        bloque = self.df_1m_raw[ts_inicio : ts_fin]
        if bloque.empty: return

        for ts, row in bloque.iterrows():
            high = row['high']
            low = row['low']
            
            long_died_now = False
            short_died_now = False

            # GESTIÓN LONG
            if self.pos_long:
                p = self.pos_long
                if high >= p['tp_max']: 
                    self._cerrar_pos(ts, p, p['tp_max'], 'MECHAZO_MAX'); self.pos_long = None
                elif low <= p['sl']: 
                    reason = 'TRAILING' if p['trailing_active'] else 'STOP_LOSS'
                    if not p['trailing_active'] and not p['tp1_hit']: long_died_now = True
                    self._cerrar_pos(ts, p, p['sl'], reason); self.pos_long = None
                elif not p['tp1_hit'] and high >= p['tp1']: self._cobrar_tp1(p, p['tp1'])
                elif not p['trailing_active'] and high >= p['tp2']: self._activar_trailing(p, high, p['tp1'])
                
                if self.pos_long and p['trailing_active']:
                    if high > p['peak_price']: p['peak_price'] = high
                    delta = p['peak_price'] - p['tp2']
                    if delta > 0:
                        inc = (delta / self.cfg.PRECIO_STEP) * self.cfg.SL_STEP
                        if (p['tp1'] + inc) > p['sl']: p['sl'] = p['tp1'] + inc

            # GESTIÓN SHORT
            if self.pos_short:
                p = self.pos_short
                if low <= p['tp_max']: 
                    self._cerrar_pos(ts, p, p['tp_max'], 'MECHAZO_MAX'); self.pos_short = None
                elif high >= p['sl']: 
                    reason = 'TRAILING' if p['trailing_active'] else 'STOP_LOSS'
                    if not p['trailing_active'] and not p['tp1_hit']: short_died_now = True
                    self._cerrar_pos(ts, p, p['sl'], reason); self.pos_short = None
                elif not p['tp1_hit'] and low <= p['tp1']: self._cobrar_tp1(p, p['tp1'])
                elif not p['trailing_active'] and low <= p['tp2']: self._activar_trailing(p, low, p['tp1'])

                if self.pos_short and p['trailing_active']:
                    if low < p['peak_price']: p['peak_price'] = low
                    delta = p['tp2'] - p['peak_price']
                    if delta > 0:
                        inc = (delta / self.cfg.PRECIO_STEP) * self.cfg.SL_STEP
                        if (p['tp1'] - inc) < p['sl']: p['sl'] = p['tp1'] - inc

            # SINCRONIZACIÓN DE ESCUDOS
            if long_died_now and self.pos_short and not self.pos_short['shield_activated']:
                if self.pos_short['sl'] > self.pos_short['entry_price']:
                    self.pos_short['sl'] = self.pos_short['entry_price']
                    self.pos_short['shield_activated'] = True

            if short_died_now and self.pos_long and not self.pos_long['shield_activated']:
                if self.pos_long['sl'] < self.pos_long['entry_price']:
                    self.pos_long['sl'] = self.pos_long['entry_price']
                    self.pos_long['shield_activated'] = True

            if not self.pos_long and not self.pos_short: break

    def _cobrar_tp1(self, p, price):
        pnl = abs(price - p['entry_price']) * (p['qty'] * self.cfg.TP1_QTY_PCT)
        p['accumulated_pnl'] += pnl
        self.capital += pnl
        p['qty'] *= (1 - self.cfg.TP1_QTY_PCT)
        p['tp1_hit'] = True
        p['sl'] = p['entry_price'] 
        p['shield_activated'] = True 

    def _activar_trailing(self, p, current_price, anchor_sl):
        p['trailing_active'] = True
        p['sl'] = anchor_sl
        p['peak_price'] = current_price

    def _cerrar_pos(self, ts, p, price, reason):
        diff = (price - p['entry_price']) if p['side'] == 'LONG' else (p['entry_price'] - price)
        pnl = diff * p['qty']
        vol = (p['entry_price'] * p['qty']) + (price * p['qty'])
        fees = vol * self.cfg.COMISION_PCT
        net_pnl = pnl - fees
        self.capital += net_pnl
        total_pnl = p['accumulated_pnl'] + net_pnl
        self.trades_history.append({'time': ts, 'type': p['side'], 'reason': reason, 'pnl': total_pnl})

    def _generar_reporte(self):
        print("\n" + "="*45)
        print("⚔️ RESULTADOS V13 (COMPOUNDING)")
        print("="*45)
        df = pd.DataFrame(self.trades_history)
        if df.empty: return
        
        total_pnl = self.capital - self.cfg.CAPITAL_INICIAL
        wins = len(df[df['pnl'] > 0])
        total = len(df)
        # Filtro corregido para BE: consideramos BE si la pérdida es menor a $10 (solo comisiones)
        # asumiendo que el escudo funcionó
        be_stops = len(df[(df['pnl'] > -15) & (df['pnl'] <= 0) & (df['reason'] == 'STOP_LOSS')])
        
        print(f"🔸 Ops Totales: {total}")
        print(f"🔸 Win Rate:    {(wins/total)*100:.1f}%")
        print(f"🔸 Salidas BE:  {be_stops} (Escudo Activo)")
        print(f"🔸 PnL Neto:    ${total_pnl:.2f} ({(total_pnl/self.cfg.CAPITAL_INICIAL)*100:.2f}%)")
        print(f"🔸 Capital Fin: ${self.capital:.2f}")
        print("="*45)

if __name__ == "__main__":
    sim = HedgingSimulator()
    sim.ejecutar()