# =============================================================================
# UBICACIÓN: laboratory/pattern_miner.py
# DESCRIPCIÓN: MINERO DE PATRONES CORTEX V1.0 (LA RED AMPLIA)
# =============================================================================

import pandas as pd
import numpy as np
import os
import sys
from datetime import datetime

# Añadir directorio raíz para importar config
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config.config import Config

class PatternMiner:
    def __init__(self):
        self.data_dir = Config.DIR_DATA
        self.report_dir = os.path.join("laboratory", "reports")
        self.symbol = Config.SYMBOL
        # Definimos la jerarquía de la "Red"
        self.anchor_tf = '4h'  # Buscamos la presa grande aquí
        self.context_tfs = ['1d', '1h', '15m', '5m'] # Redes de apoyo
        
    def cargar_data(self):
        """Carga todos los DataFrames en memoria."""
        print("⏳ CORTEX: Cargando mapas del océano (DataFrames)...")
        dfs = {}
        all_tfs = [self.anchor_tf] + self.context_tfs
        
        for tf in all_tfs:
            path = os.path.join(self.data_dir, f"{self.symbol}_{tf}.csv")
            if os.path.exists(path):
                df = pd.read_csv(path)
                # Convertir a datetime para sincronizar la red
                df['datetime'] = pd.to_datetime(df['timestamp'], unit='ms')
                df.set_index('datetime', inplace=True)
                dfs[tf] = df
            else:
                print(f"⚠️ Alerta: No se encontró data para {tf}")
        return dfs

    def detectar_eventos_macro(self, df_anchor):
        """
        Identifica los 'Movimientos Fuertes' en la temporalidad mayor.
        Criterio: Velas con cuerpo > 2 veces el promedio (ATR implícito)
        """
        print(f"🔎 Escaneando el horizonte en {self.anchor_tf}...")
        df = df_anchor.copy()
        
        # Calcular tamaño del cuerpo (Absoluto)
        df['body_size'] = abs(df['close'] - df['open'])
        avg_body = df['body_size'].rolling(50).mean()
        
        # Filtro: Cuerpo es 2.5 veces más grande que el promedio reciente
        # Esto indica una "Inyección de Volatilidad" (Institucional)
        eventos = df[df['body_size'] > (avg_body * 2.5)]
        
        print(f"🎯 Se detectaron {len(eventos)} eventos de desplazamiento mayor.")
        return eventos

    def lanzar_red_amplia(self, eventos, mapa_dfs):
        """
        Captura la 'Foto Panorámica' alrededor de cada evento.
        """
        if eventos.empty: return
        
        resultados = []
        ventana_velas = 20 # Velas antes y después para ver el contexto
        
        print("🕸️ Lanzando la red amplia (Correlación Multitemporal)...")
        
        for tiempo_evento, fila_evento in eventos.iterrows():
            # Definir ventana de tiempo del evento (en segundos para buscar en otros TFs)
            ts_evento = fila_evento['timestamp']
            
            snapshot = {
                'evento_id': ts_evento,
                'fecha': tiempo_evento,
                'anchor_tf': self.anchor_tf,
                'tipo_movimiento': 'ALCISTA' if fila_evento['close'] > fila_evento['open'] else 'BAJISTA',
                'magnitud_pct': (fila_evento['body_size'] / fila_evento['open']) * 100
            }
            
            # 1. Capturar datos del ANCHOR (4H)
            self._extraer_metricas(snapshot, mapa_dfs[self.anchor_tf], tiempo_evento, self.anchor_tf)
            
            # 2. Capturar datos de CONTEXTO (1D, 1H, 15m, 5m)
            # Usamos 'asof' para encontrar la vela más cercana en el tiempo exacto
            for tf in self.context_tfs:
                if tf in mapa_dfs:
                    self._extraer_metricas(snapshot, mapa_dfs[tf], tiempo_evento, tf)
            
            resultados.append(snapshot)
            
        return pd.DataFrame(resultados)

    def _extraer_metricas(self, snapshot_dict, df, target_time, tf_label):
        """
        Extrae indicadores clave en el momento T y sus variaciones previas.
        """
        # Buscar el índice más cercano (por si las horas no calzan exacto en TFs menores)
        try:
            idx = df.index.get_indexer([target_time], method='nearest')[0]
            if idx < 5 or idx >= len(df): return # Sin datos suficientes
            
            row_t = df.iloc[idx]      # Momento del evento
            row_prev = df.iloc[idx-1] # Vela anterior
            row_start = df.iloc[idx-5] # 5 velas antes (Inicio del impulso?)
            
            # --- CAPTURA DE DATOS (LA CARNADA) ---
            
            # A. Estado actual (Foto)
            snapshot_dict[f'{tf_label}_rsi'] = row_t.get('rsi', 0)
            snapshot_dict[f'{tf_label}_adx'] = row_t.get('adx', 0)
            snapshot_dict[f'{tf_label}_volumen'] = row_t.get('volume', 0)
            
            # B. Dinámica (Video) - ¿Cómo venía cambiando?
            # Delta RSI (Velocidad de cambio)
            snapshot_dict[f'{tf_label}_delta_rsi_1v'] = row_t.get('rsi', 0) - row_prev.get('rsi', 0)
            
            # Delta Precio (¿Ya venía subiendo?)
            cambio_precio_5v = (row_t['close'] - row_start['open']) / row_start['open']
            snapshot_dict[f'{tf_label}_cambio_5v_pct'] = cambio_precio_5v * 100
            
            # C. Tendencia (Contexto)
            ema_200 = row_t.get('ema_200', 0)
            close = row_t['close']
            snapshot_dict[f'{tf_label}_trend_200'] = 'BULL' if close > ema_200 else 'BEAR'
            
        except Exception as e:
            pass # Si falla un dato, seguimos pescando lo demás

    def guardar_analisis(self, df_resultados):
        if df_resultados is None or df_resultados.empty:
            print("⚠️ La red subió vacía. Ajusta los parámetros de búsqueda.")
            return
            
        filename = f"RADIOGRAFIA_MERCADO_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
        path = os.path.join(self.report_dir, filename)
        
        df_resultados.to_csv(path, index=False)
        print(f"\n✅ REPORTE GENERADO EXITOSAMENTE:")
        print(f"📂 Archivo: {path}")
        print(f"📊 Muestras capturadas: {len(df_resultados)}")
        print(f"💡 Sugerencia: Abre este CSV en Excel para filtrar por 'magnitud_pct' y ver qué hacían los indicadores.")

if __name__ == "__main__":
    miner = PatternMiner()
    dfs = miner.cargar_data()
    eventos = miner.detectar_eventos_macro(dfs[miner.anchor_tf])
    radiografia = miner.lanzar_red_amplia(eventos, dfs)
    miner.guardar_analisis(radiografia)