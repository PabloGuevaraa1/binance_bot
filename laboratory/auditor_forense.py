# =============================================================================
# UBICACIÓN: laboratory/auditor_forense.py
# DESCRIPCIÓN: AUDITOR DE CADÁVERES (ANÁLISIS DE PÉRDIDAS Y RETORNOS)
# =============================================================================

import pandas as pd
import pandas_ta as ta
import numpy as np
import os
import sys

# Hack para importar desde la raíz
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

class ConfigAudit:
    SYMBOL = "AAVEUSDT"
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    DATA_PATH = os.path.join(BASE_DIR, "data", "historical")
    
    # PARAMETROS DE LA ESTRATEGIA (Los mismos del Simulador V10)
    W_ADX, W_RSI, W_TREND, W_VOL = 0.5, 0.1, 0.2, 0.2
    FILTRO_ADX_MIN = 25
    RSI_SOBREVENTA = 40
    UMBRAL_DISPARO = 65
    
    # GEOMETRÍA ACTUAL (La que estamos auditando)
    SL_ACTUAL_PCT = 0.015  # 1.5% (Lo que usamos ahora)
    RR_TP1 = 2.0           # 3.0%
    RR_TP2 = 4.0           # 6.0%

class LossAuditor:
    def __init__(self):
        self.cfg = ConfigAudit
        self.df_1m = None
        self.reporte_muertes = []
        
        print(f"🕵️ INICIANDO AUDITORÍA FORENSE ({self.cfg.SYMBOL})")
        print(f"🎯 Objetivo: Analizar si las pérdidas fueron por 'Dirección' o 'Barrida'.")
    
    def cargar_datos(self):
        file = os.path.join(self.cfg.DATA_PATH, f"{self.cfg.SYMBOL}_1m.csv")
        if not os.path.exists(file): return None
        print("⏳ Cargando datos de alta resolución...")
        df = pd.read_csv(file)
        df['datetime'] = pd.to_datetime(df['timestamp'], unit='ms')
        df.set_index('datetime', inplace=True)
        self.df_1m = df.copy()
        
        # Generar señales (Resampling simplificado para velocidad)
        df_15m = df.resample('15min').agg({'open':'first', 'high':'max', 'low':'min', 'close':'last', 'volume':'sum'}).dropna()
        df_1h = df.resample('1h').agg({'close':'last', 'high':'max', 'low':'min', 'volume':'sum'}).dropna()
        
        df_1h.ta.adx(length=14, append=True)
        df_1h.ta.ema(length=200, append=True)
        df_15m.ta.rsi(length=14, append=True)
        
        # Merge
        df_sim = df_15m.copy()
        df_sim['adx_1h'] = df_1h['ADX_14'].reindex(df_15m.index, method='ffill')
        df_sim['ema_200_1h'] = df_1h['EMA_200'].reindex(df_15m.index, method='ffill')
        
        return df_sim.dropna()

    def ejecutar_auditoria(self):
        df_signals = self.cargar_datos()
        if df_signals is None: return
        
        print(f"⚡ Reconstruyendo crímenes (Simulando entradas)...")
        
        for ts, row in df_signals.iterrows():
            # 1. ¿Hubiera entrado el bot aquí?
            score = self._calcular_score(row)
            if score >= self.cfg.UMBRAL_DISPARO:
                self._analizar_evento(ts, row['close'])

        self._imprimir_veredicto()

    def _calcular_score(self, row):
        c = self.cfg
        s = 0
        if row.get('adx_1h', 0) > c.FILTRO_ADX_MIN: s += 100 * c.W_ADX
        if row.get('RSI_14', 50) < c.RSI_SOBREVENTA: s += 100 * c.W_RSI
        if row['close'] > row.get('ema_200_1h', 0): s += 100 * c.W_TREND
        if row['volume'] > 0: s += 50 * c.W_VOL
        return s

    def _analizar_evento(self, entry_time, entry_price):
        # Definir niveles
        sl_price = entry_price * (1 - self.cfg.SL_ACTUAL_PCT)
        tp1_price = entry_price * (1 + (self.cfg.SL_ACTUAL_PCT * self.cfg.RR_TP1))
        
        # Buscar en el futuro (Ventana de 4 horas)
        end_time = entry_time + pd.Timedelta(hours=4)
        future_data = self.df_1m[entry_time:end_time]
        
        if future_data.empty: return

        # Simular qué pasó primero
        hit_sl = False
        hit_tp = False
        lowest_price = entry_price
        
        for ts, candle in future_data.iterrows():
            low = candle['low']
            high = candle['high']
            
            # Rastrear el punto más bajo alcanzado (Drawdown Máximo)
            if low < lowest_price: lowest_price = low
            
            # Chequear SL actual
            if low <= sl_price and not hit_tp:
                hit_sl = True
                # NO cortamos aquí, seguimos mirando (Modo Fantasma) para ver si revivía
            
            # Chequear TP
            if high >= tp1_price:
                hit_tp = True
                break # Si llegó al TP, termina el análisis del evento
        
        # CLASIFICACIÓN DEL EVENTO
        mae_pct = (entry_price - lowest_price) / entry_price # Máxima Excursión Adversa %
        
        if hit_sl:
            tipo = "MUERTE_REAL"
            recuperable = False
            
            # ¿Si hubiéramos tenido un SL más ancho, ganábamos?
            if hit_tp: 
                tipo = "BARRIDA_LIQUIDEZ" # Nos sacó y se fue al TP
                recuperable = True
            
            self.reporte_muertes.append({
                'time': entry_time,
                'tipo': tipo,
                'mae_pct': mae_pct * 100, # Convertir a % legible (ej. 1.8%)
                'sl_actual_pct': self.cfg.SL_ACTUAL_PCT * 100
            })

    def _imprimir_veredicto(self):
        df = pd.DataFrame(self.reporte_muertes)
        if df.empty: return

        total_muertes = len(df)
        barridas = len(df[df['tipo'] == 'BARRIDA_LIQUIDEZ'])
        muertes_reales = len(df[df['tipo'] == 'MUERTE_REAL'])
        
        pct_barridas = (barridas / total_muertes) * 100
        avg_mae_barridas = df[df['tipo'] == 'BARRIDA_LIQUIDEZ']['mae_pct'].mean()
        max_mae_barridas = df[df['tipo'] == 'BARRIDA_LIQUIDEZ']['mae_pct'].quantile(0.90) # 90% de los casos

        print("\n" + "="*50)
        print("🩺 AUDITORÍA FORENSE DE PÉRDIDAS")
        print("="*50)
        print(f"💀 Total Operaciones Analizadas (SL Hits): {total_muertes}")
        print(f"📉 Muertes Reales (Mala Dirección):      {muertes_reales}")
        print(f"🎣 Barridas de Liquidez (Fake Outs):     {barridas} ({pct_barridas:.1f}%)")
        print("-" * 30)
        
        if barridas > 0:
            print(f"💡 ANÁLISIS DE LAS BARRIDAS (Trade recuperable):")
            print(f"   El precio bajó en promedio un:        -{avg_mae_barridas:.2f}%")
            print(f"   Para salvar el 90% de estas barridas")
            print(f"   necesitarías un Stop Loss de:         -{max_mae_barridas:.2f}%")
            
            recomendacion = max_mae_barridas + 0.1 # Un poco de aire
            print(f"\n✅ RECOMENDACIÓN TÉCNICA:")
            print(f"   Aumentar SL Inicial de {self.cfg.SL_ACTUAL_PCT*100}% a -> {recomendacion:.2f}%")
            print(f"   Esto recuperaría aprox. {barridas} trades ganadores.")
        else:
            print("\n✅ El Stop Loss actual está bien calibrado.")
            print("   Las pérdidas son por mala dirección, no por ruido.")

if __name__ == "__main__":
    auditor = LossAuditor()
    auditor.ejecutar_auditoria()