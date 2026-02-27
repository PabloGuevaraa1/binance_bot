# =============================================================================
# UBICACIÓN: laboratory/simulador_cortex.py
# DESCRIPCIÓN: SIMULADOR V10 - CONTABILIDAD REAL (TOTAL PNL)
# =============================================================================

import pandas as pd
import pandas_ta as ta
import numpy as np
import os
import sys

# Hack para importar desde la raíz
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

class ConfigLab:
    # --- 1. DATOS Y ENTORNO ---
    SYMBOL = "AAVEUSDT"
    CAPITAL_INICIAL = 1000.0
    LEVERAGE = 5              
    COMISION_PCT = 0.0004     
    
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    DATA_PATH = os.path.join(BASE_DIR, "data", "historical")

    # --- 2. GESTIÓN DE RIESGO ---
    MODO_RIESGO = "FIJO_USD"  
    RIESGO_USD = 30.0         
    
    # --- 3. GEOMETRÍA DEL TRADE ---
    RR_TP1 = 2.0              # Ratio 1:2 
    RR_TP2 = 4.0              # Ratio 1:4 (Activación Trailing)
    RR_TP_MAX = 8.0           # Ratio 1:8 (Hard TP)
    
    TP1_QTY_PCT = 0.50        
    
    # --- 4. TRAMPA DINÁMICA (VELOCIDAD 1.5x) ---
    PRECIO_STEP = 0.02
    SL_STEP     = 0.03
    
    # --- 5. ADN ESTRATÉGICO ---
    W_ADX = 0.5
    W_VOL = 0.2
    W_RSI = 0.1
    W_TREND = 0.2
    
    UMBRAL_DISPARO = 65       
    FILTRO_ADX_MIN = 25       
    RSI_SOBREVENTA = 40       

class CortexSimulator:
    def __init__(self):
        self.cfg = ConfigLab
        self.capital = self.cfg.CAPITAL_INICIAL
        self.trades_history = []
        self.posicion_activa = None
        self.df_1m_raw = None
        
        print(f"🔬 INICIANDO SIMULADOR CORTEX V10 (CONTABILIDAD TOTAL)")
        print(f"💰 Riesgo: ${self.cfg.RIESGO_USD} | Trailing 1:{self.cfg.RR_TP2} | Mechazo 1:{self.cfg.RR_TP_MAX}")
    
    def cargar_y_preparar_datos(self):
        file = os.path.join(self.cfg.DATA_PATH, f"{self.cfg.SYMBOL}_1m.csv")
        if not os.path.exists(file):
            print(f"❌ Error: No encuentro {file}")
            return None

        print("⏳ Procesando datos...")
        df = pd.read_csv(file)
        df['datetime'] = pd.to_datetime(df['timestamp'], unit='ms')
        df.set_index('datetime', inplace=True)
        self.df_1m_raw = df.copy() 
        
        # Contexto 1H
        df_1h = df.resample('1h').agg({'open':'first', 'high':'max', 'low':'min', 'close':'last', 'volume':'sum'}).dropna()
        df_1h.ta.adx(length=14, append=True)
        df_1h.ta.ema(length=200, append=True)
        
        # Gatillo 15m
        df_15m = df.resample('15min').agg({'open':'first', 'high':'max', 'low':'min', 'close':'last', 'volume':'sum'}).dropna()
        df_15m.ta.rsi(length=14, append=True)
        
        # Merge
        df_sim = df_15m.copy()
        df_sim['adx_1h'] = df_1h['ADX_14'].reindex(df_15m.index, method='ffill')
        df_sim['ema_200_1h'] = df_1h['EMA_200'].reindex(df_15m.index, method='ffill')
        
        return df_sim.dropna()

    def calcular_score_entrada(self, row):
        score = 0
        dna = self.cfg
        if row.get('adx_1h', 0) > dna.FILTRO_ADX_MIN: score += (100 * dna.W_ADX)
        if row.get('RSI_14', 50) < dna.RSI_SOBREVENTA: score += (100 * dna.W_RSI)
        if row['close'] > row.get('ema_200_1h', 0): score += (100 * dna.W_TREND)
        if row['volume'] > 0: score += (50 * dna.W_VOL) 
        return score

    def ejecutar(self):
        df = self.cargar_y_preparar_datos()
        if df is None: return

        print(f"⚡ Simulando V10...")
        
        for ts_15m, row in df.iterrows():
            if self.posicion_activa:
                se_cerro = self._micro_gestion_1m(ts_15m)
                if se_cerro: continue 
            
            if self.posicion_activa is None:
                score = self.calcular_score_entrada(row)
                if score >= self.cfg.UMBRAL_DISPARO:
                    self._abrir_posicion(ts_15m, row, score)

        self._generar_reporte_final()

    def _micro_gestion_1m(self, ts_inicio_15m):
        ts_fin_15m = ts_inicio_15m + pd.Timedelta(minutes=15)
        bloque_1m = self.df_1m_raw[ts_inicio_15m : ts_fin_15m]
        if bloque_1m.empty: return False

        for ts_1m, row_1m in bloque_1m.iterrows():
            pos = self.posicion_activa
            if not pos: return True

            high = row_1m['high']
            low = row_1m['low']
            
            # 0. MECHAZO KILLER (1:8)
            if high >= pos['tp_max']:
                self._cerrar_trade(ts_1m, pos['tp_max'], 'MECHAZO_MAX_WIN')
                return True

            # A. STOP LOSS / TRAILING
            if low <= pos['sl']:
                reason = 'TRAILING_STOP' if pos['trailing_active'] else 'STOP_LOSS'
                self._cerrar_trade(ts_1m, pos['sl'], reason)
                return True

            # B. TP1 (1:2)
            if not pos['tp1_hit'] and high >= pos['tp1']:
                pnl_parcial = (pos['tp1'] - pos['entry_price']) * (pos['qty'] * self.cfg.TP1_QTY_PCT)
                
                # REGISTRAMOS LA GANANCIA PARCIAL EN LA MEMORIA DEL TRADE
                pos['accumulated_pnl'] += pnl_parcial
                
                # Actualizamos capital y posición
                self.capital += pnl_parcial
                pos['qty'] *= (1 - self.cfg.TP1_QTY_PCT)
                pos['tp1_hit'] = True
                pos['sl'] = pos['entry_price'] # BE

            # C. TP2 -> TRAILING
            if not pos['trailing_active'] and high >= pos['tp2']:
                pos['trailing_active'] = True
                pos['sl'] = pos['tp1'] 
                pos['trailing_activation_price'] = pos['tp2']
                pos['peak_price'] = high

            if pos['trailing_active']:
                if high > pos['peak_price']: pos['peak_price'] = high
                delta = pos['peak_price'] - pos['trailing_activation_price']
                if delta < 0: delta = 0
                
                steps = delta / self.cfg.PRECIO_STEP
                increase = steps * self.cfg.SL_STEP
                new_sl = pos['tp1'] + increase
                
                if new_sl > pos['sl']:
                    pos['sl'] = new_sl
                    if pos['sl'] >= pos['peak_price']:
                        self._cerrar_trade(ts_1m, pos['peak_price'], 'TRAILING_COLLISION')
                        return True
        return False

    def _abrir_posicion(self, ts, row, score):
        price = row['close']
        sl_dist = price * 0.015 
        sl_price = price - sl_dist
        
        if self.cfg.MODO_RIESGO == "FIJO_USD":
            qty = self.cfg.RIESGO_USD / (price - sl_price)
        else:
            qty = (self.capital * self.cfg.PCT_CAPITAL * 5) / price
            
        risk_per_share = price - sl_price
        
        self.posicion_activa = {
            'entry_time': ts,
            'entry_price': price,
            'qty': qty,
            'sl': sl_price,
            'tp1': price + (risk_per_share * self.cfg.RR_TP1),
            'tp2': price + (risk_per_share * self.cfg.RR_TP2),
            'tp_max': price + (risk_per_share * self.cfg.RR_TP_MAX),
            'tp1_hit': False,
            'trailing_active': False,
            'trailing_activation_price': 0.0,
            'peak_price': 0.0,
            'accumulated_pnl': 0.0 # Acumulador de ganancias parciales
        }

    def _cerrar_trade(self, ts, exit_price, reason):
        pos = self.posicion_activa
        
        # PnL del cierre final
        pnl_final = (exit_price - pos['entry_price']) * pos['qty']
        
        # Fees Totales (Estimados sobre volumen total operado)
        # Nota: Simplificado. En real sería fee de entrada + fee parcial + fee salida.
        # Aquí asumimos fee sobre el volumen de cierre + fee entrada proporcional.
        vol_cierre = exit_price * pos['qty']
        fees = vol_cierre * self.cfg.COMISION_PCT 
        
        pnl_neto_cierre = pnl_final - fees
        self.capital += pnl_neto_cierre
        
        # PNL TOTAL DEL TRADE = Lo acumulado en TP1 + Lo del cierre
        total_trade_pnl = pos['accumulated_pnl'] + pnl_neto_cierre
        
        self.trades_history.append({
            'time': ts, 
            'reason': reason, 
            'pnl': total_trade_pnl # ¡ESTE ES EL DATO CORRECTO PARA WIN RATE!
        })
        self.posicion_activa = None

    def _generar_reporte_final(self):
        print("\n" + "="*45)
        print("📊 RESULTADOS V10 (CONTABILIDAD REAL)")
        print("="*45)
        df = pd.DataFrame(self.trades_history)
        if df.empty: return
        
        wins = len(df[df['pnl'] > 0])
        total = len(df)
        pnl_total = self.capital - self.cfg.CAPITAL_INICIAL
        
        # Métricas Avanzadas
        avg_win = df[df['pnl'] > 0]['pnl'].mean()
        avg_loss = df[df['pnl'] <= 0]['pnl'].mean()
        
        print(f"🔸 Trades Totales: {total}")
        print(f"🔸 Win Rate Real:  {(wins/total)*100:.2f}%")
        print(f"🔸 PnL Neto:       ${pnl_total:.2f} ({(pnl_total/self.cfg.CAPITAL_INICIAL)*100:.2f}%)")
        print(f"🔸 Promedio Win:   ${avg_win:.2f}")
        print(f"🔸 Promedio Loss:  ${avg_loss:.2f}")
        print(f"🔸 Capital Final:  ${self.capital:.2f}")
        print("="*45)

if __name__ == "__main__":
    sim = CortexSimulator()
    sim.ejecutar()