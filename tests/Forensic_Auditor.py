# =============================================================================
# UBICACIÓN: tests/Forensic_Auditor.py
# DESCRIPCIÓN: AUDITOR FORENSE "PELÍCULA COMPLETA" (V3.0 - MULTI-ESCENA)
# =============================================================================
# REGLAS DE ORO CUMPLIDAS:
# 1. Paridad Total: Usa tools.StructureScanner_2.
# 2. Multi-Timeframe: Analiza 1m, 3m, 5m, 15m, 1h, 4h.
# 3. Triple Escena: Genera la "Película" (±10 velas) para:
#    - A: El momento de la ENTRADA.
#    - B: El momento de la MEJOR SALIDA (Max MFE).
#    - C: El momento del PEOR SUSTO (Max Retroceso/Breath).
# =============================================================================

import pandas as pd
import numpy as np
import os
import sys
import glob
from datetime import datetime, timedelta

# --- 1. SETUP DE RUTAS E IMPORTACIONES ---
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(BASE_DIR)

try:
    from tools.StructureScanner_2 import StructureScanner
    print("✅ [SISTEMA] StructureScanner_2 importado correctamente.")
except ImportError as e:
    print(f"❌ [ERROR] No se pudo importar StructureScanner_2: {e}")
    sys.exit(1)

# --- 2. CONFIGURACIÓN DE AUDITORÍA ---
SYMBOL = "AAVEUSDT" # Ajustar según necesidad
TIMEFRAMES_CARGA = ['1m', '3m', '5m', '15m', '1h', '4h']
TIMEFRAMES_PELICULA = ['1m', '3m', '5m', '15m'] # TFs para las fotos ±10

# Criterios de Selección (Gamma V4.6 Sniper)
RSI_SOBREVENDIDO = 30
RSI_SOBRECOMPRADO = 70
DISTANCIA_FIBO_MAX = 0.008  # 0.8%

# Parámetros de la "Película"
VELAS_ANTES = 10
VELAS_DESPUES = 10
VENTANA_SEGUIMIENTO_HORAS = 6 # Tiempo máximo que vigilamos la operación

# =============================================================================
# 3. GESTOR DE DATOS (DATA LOADER)
# =============================================================================
class DataLoader:
    def __init__(self, base_dir, symbol):
        self.base_dir = base_dir
        self.symbol = symbol
        self.data = {}
        self.mapas_fvg = {}

    def cargar_todo(self):
        print(f"⏳ [CARGADOR] Leyendo datos para {self.symbol}...")
        
        # A. Cargar Métricas (OHLCV + Indicadores)
        for tf in TIMEFRAMES_CARGA:
            # Intentar patrón estándar o el del archivo subido
            patrones = [
                f"{self.symbol}_{tf}.csv",           # Estándar
                f"{self.symbol}_metrics_{tf}.csv"    # Alternativo
            ]
            
            df = None
            path_encontrado = ""
            
            for p in patrones:
                path = os.path.join(self.base_dir, "data", "historical", p)
                if os.path.exists(path):
                    df = pd.read_csv(path)
                    path_encontrado = path
                    break
            
            if df is not None:
                # Normalizar columnas
                df.columns = [c.lower().strip() for c in df.columns]
                
                # Procesar Timestamp
                if 'timestamp' in df.columns:
                    sample = df['timestamp'].iloc[0]
                    unit = 'ms' if sample > 1000000000000 else 's'
                    df['timestamp'] = pd.to_datetime(df['timestamp'], unit=unit)
                    df.set_index('timestamp', inplace=True)
                    self.data[tf] = df
                    print(f"   🔹 {tf}: {len(df)} velas cargadas desde {os.path.basename(path_encontrado)}.")
                else:
                    print(f"   ⚠️ {tf}: Error - Columna 'timestamp' no encontrada.")
            else:
                print(f"   ⚠️ {tf}: Archivo NO encontrado.")

        # B. Cargar Mapas FVG
        # Patrón esperado: mapa_fvg_1d.csv (sin símbolo a veces) o AAVEUSDT_mapa_fvg_1d.csv
        for tf in TIMEFRAMES_CARGA:
            patrones_fvg = [
                f"mapa_fvg_{tf}.csv",
                f"{self.symbol}_mapa_fvg_{tf}.csv"
            ]
            
            for p in patrones_fvg:
                path = os.path.join(self.base_dir, "data", "historical", "mapas_fvg", p)
                if os.path.exists(path):
                    try:
                        df_fvg = pd.read_csv(path)
                        # Normalizar
                        df_fvg.columns = [c.lower().strip() for c in df_fvg.columns]
                        self.mapas_fvg[tf] = df_fvg
                        print(f"   🔸 FVG {tf}: Mapa cargado ({len(df_fvg)} zonas).")
                        break
                    except Exception as e:
                        print(f"   ⚠️ Error leyendo FVG {tf}: {e}")

        # Validación Crítica
        if '1m' not in self.data or '15m' not in self.data:
            raise Exception("❌ ERROR CRÍTICO: Faltan datos de 1m o 15m. Imposible auditar.")

    def obtener_ventana(self, tf, timestamp_centro):
        """Extrae el slice exacto de -10 a +10 velas alrededor de un timestamp"""
        if tf not in self.data: return None
        df = self.data[tf]
        
        try:
            # Buscar el índice más cercano al timestamp solicitado
            idx_loc = df.index.get_indexer([timestamp_centro], method='nearest')[0]
            
            start = idx_loc - VELAS_ANTES
            end = idx_loc + VELAS_DESPUES + 1 
            
            if start < 0 or end > len(df): return None
            
            return df.iloc[start:end].copy()
        except:
            return None

# =============================================================================
# 4. MOTOR FORENSE (ENGINE)
# =============================================================================
class ForensicEngine:
    def __init__(self, loader):
        self.loader = loader
        self.scanners = {}
        
        print("⚙️ [MOTOR] Inicializando Scanners Estructurales (StructureScanner_2)...")
        for tf in ['1h', '4h']:
            if tf in self.loader.data:
                self.scanners[tf] = StructureScanner(self.loader.data[tf])
                self.scanners[tf].precompute()

    def _calcular_distancia_fibo(self, precio, timestamp, tf_contexto='1h'):
        """Usa la lógica oficial del bot para validar estructura"""
        if tf_contexto not in self.scanners: return 999
        scanner = self.scanners[tf_contexto]
        
        try:
            # Obtener índice entero
            idx = self.loader.data[tf_contexto].index.get_indexer([timestamp], method='pad')[0]
            
            # Consultar contexto
            ctx = scanner.get_fibonacci_context(idx)
            if not ctx or 'fibs' not in ctx: return 999
            
            fibs = ctx['fibs'].values()
            dist = min([abs(precio - f)/precio for f in fibs])
            return dist
        except:
            return 999

    def analizar_recorrido(self, timestamp_entrada, precio_entrada, tipo_orden):
        """
        Analiza el futuro minuto a minuto para encontrar:
        1. Dónde debió salir (Max MFE).
        2. Dónde sufrió más (Max Retroceso/Breath).
        """
        df_1m = self.loader.data['1m']
        tiempo_limite = timestamp_entrada + timedelta(hours=VENTANA_SEGUIMIENTO_HORAS)
        
        ventana_futura = df_1m.loc[timestamp_entrada:tiempo_limite]
        if ventana_futura.empty: return None

        # Variables de Rastreo
        mfe_pct = 0.0          # Max Favorable Excursion
        mae_pct = 0.0          # Max Adverse Excursion
        max_retroceso_pct = 0.0 # Max "Respiro" (Drawdown desde el pico)
        
        ts_max_mfe = timestamp_entrada
        ts_max_respiro = timestamp_entrada
        
        pico_maximo = precio_entrada
        valle_minimo = precio_entrada
        
        for ts_actual, vela in ventana_futura.iterrows():
            alto = vela['high']
            bajo = vela['low']
            
            if tipo_orden == 'LONG':
                # --- MFE (Ganancia Máxima Potencial) ---
                if alto > pico_maximo:
                    pico_maximo = alto
                    mfe_actual = (pico_maximo - precio_entrada) / precio_entrada
                    if mfe_actual > mfe_pct:
                        mfe_pct = mfe_actual
                        ts_max_mfe = ts_actual
                
                # --- MAE (Riesgo de Stop Loss Inicial) ---
                mae_actual = (precio_entrada - bajo) / precio_entrada
                if mae_actual > mae_pct:
                    mae_pct = mae_actual
                
                # --- RETROCESO (Respiro para Trailing) ---
                # Cuánto ha caído desde el punto más alto alcanzado hasta ahora
                if pico_maximo > precio_entrada:
                    drawdown_actual = (pico_maximo - bajo) / pico_maximo
                    if drawdown_actual > max_retroceso_pct:
                        max_retroceso_pct = drawdown_actual
                        ts_max_respiro = ts_actual
                        
            elif tipo_orden == 'SHORT':
                # --- MFE ---
                if bajo < valle_minimo:
                    valle_minimo = bajo
                    mfe_actual = (precio_entrada - valle_minimo) / precio_entrada
                    if mfe_actual > mfe_pct:
                        mfe_pct = mfe_actual
                        ts_max_mfe = ts_actual
                        
                # --- MAE ---
                mae_actual = (alto - precio_entrada) / precio_entrada
                if mae_actual > mae_pct:
                    mae_pct = mae_actual
                    
                # --- RETROCESO ---
                # Cuánto ha subido desde el punto más bajo alcanzado
                if valle_minimo < precio_entrada:
                    drawdown_actual = (alto - valle_minimo) / valle_minimo
                    if drawdown_actual > max_retroceso_pct:
                        max_retroceso_pct = drawdown_actual
                        ts_max_respiro = ts_actual

        return {
            'mfe_pct': mfe_pct,
            'mae_pct': mae_pct,
            'max_retroceso_pct': max_retroceso_pct,
            'ts_entrada': timestamp_entrada,
            'ts_salida_ideal': ts_max_mfe,
            'ts_peor_susto': ts_max_respiro
        }

    def _extraer_escena(self, timestamp, prefijo_escena):
        """
        Genera la 'foto' (secuencia plana) de todos los TFs alrededor del timestamp.
        Devuelve un diccionario con claves como: 'ESCENA_A_15m_T-1_rsi'
        """
        datos_escena = {}
        
        columnas_interes = ['close', 'rsi', 'macd_hist', 'atr', 'volume', 'bb_width']
        
        for tf in TIMEFRAMES_PELICULA:
            df_slice = self.loader.obtener_ventana(tf, timestamp)
            
            if df_slice is None: continue
            
            # Recorrer el slice (aprox 21 filas)
            for i in range(len(df_slice)):
                offset = i - VELAS_ANTES
                etiqueta = f"T{offset:+d}" if offset != 0 else "T0" # Ej: T-5, T0, T+3
                
                fila = df_slice.iloc[i]
                
                for col in columnas_interes:
                    if col in fila:
                        clave = f"{prefijo_escena}_{tf}_{etiqueta}_{col}"
                        datos_escena[clave] = fila[col]
                        
        return datos_escena

    def ejecutar_simulacion(self):
        print("\n🎬 [ACCION] Iniciando Rodaje de la Simulación...")
        df_15m = self.loader.data['15m']
        reporte_maestro = []
        
        total = len(df_15m)
        
        for i, (ts, row) in enumerate(df_15m.iterrows()):
            if i % 500 == 0: print(f"   🎥 Procesando vela {i}/{total}...")
            
            # --- 1. DETECCIÓN DE SEÑAL (REPLICA EXACTA) ---
            rsi = row.get('rsi', 50)
            senal = None
            
            # Solo calculamos Fibo si el RSI está en zona de gatillo (optimización)
            if rsi < RSI_SOBREVENDIDO or rsi > RSI_SOBRECOMPRADO:
                dist_fibo = self._calcular_distancia_fibo(row['close'], ts, '1h')
                
                if dist_fibo < DISTANCIA_FIBO_MAX:
                    if rsi < RSI_SOBREVENDIDO: senal = 'LONG'
                    elif rsi > RSI_SOBRECOMPRADO: senal = 'SHORT'
            
            if not senal: continue
            
            # --- 2. ANÁLISIS DE RESULTADOS (FUTURO) ---
            resultado = self.analizar_recorrido(ts, row['close'], senal)
            if not resultado: continue
            
            # --- 3. CONSTRUCCIÓN DEL REGISTRO ---
            fila_maestra = {
                'TIMESTAMP': ts,
                'SIGNAL': senal,
                'PRECIO_ENTRADA': row['close'],
                'FIBO_DIST': dist_fibo,
                'RESULTADO_MFE_PCT': resultado['mfe_pct'],
                'RESULTADO_MAE_PCT': resultado['mae_pct'],
                'MAX_RETROCESO_PCT': resultado['max_retroceso_pct'], # Clave para Trailing
                'DURACION_MINUTOS': (resultado['ts_salida_ideal'] - ts).total_seconds() / 60
            }
            
            # --- 4. RODAJE DE LAS 3 ESCENAS ---
            
            # ESCENA A: ENTRADA (Contexto inicial)
            escena_entrada = self._extraer_escena(ts, "A_ENTRADA")
            fila_maestra.update(escena_entrada)
            
            # ESCENA B: SALIDA IDEAL (Cómo se veían los indicadores en el pico)
            escena_salida = self._extraer_escena(resultado['ts_salida_ideal'], "B_SALIDA")
            fila_maestra.update(escena_salida)
            
            # ESCENA C: MAXIMO RESPIRO (Cómo se veían cuando el precio corregía)
            escena_susto = self._extraer_escena(resultado['ts_peor_susto'], "C_RESPIRO")
            fila_maestra.update(escena_susto)
            
            reporte_maestro.append(fila_maestra)
            
        return pd.DataFrame(reporte_maestro)

# =============================================================================
# 5. EJECUCIÓN PRINCIPAL
# =============================================================================
if __name__ == "__main__":
    print(f"🔬 AUDITOR FORENSE v3.0 | Objetivo: {SYMBOL}")
    print("="*60)
    
    # 1. Cargar
    cargador = DataLoader(BASE_DIR, SYMBOL)
    try:
        cargador.cargar_todo()
    except Exception as e:
        print(e)
        sys.exit(1)
        
    # 2. Motor
    motor = ForensicEngine(cargador)
    df_resultados = motor.ejecutar_simulacion()
    
    # 3. Reporte
    if not df_resultados.empty:
        ts_str = datetime.now().strftime("%Y%m%d_%H%M")
        nombre_archivo = f"REPORTE_FORENSE_FULL_MOVIE_{SYMBOL}_{ts_str}.csv"
        ruta_salida = os.path.join(BASE_DIR, "reports", nombre_archivo)
        
        os.makedirs(os.path.dirname(ruta_salida), exist_ok=True)
        
        df_resultados.to_csv(ruta_salida, index=False)
        print("\n" + "="*60)
        print(f"✅ AUDITORÍA COMPLETADA EXITOSAMENTE")
        print(f"📄 Reporte generado: {ruta_salida}")
        print(f"📊 Eventos Analizados: {len(df_resultados)}")
        print(f"📈 Promedio MFE (Potencial): {df_resultados['RESULTADO_MFE_PCT'].mean()*100:.2f}%")
        print(f"📉 Promedio Retroceso (Calibración Trailing): {df_resultados['MAX_RETROCESO_PCT'].mean()*100:.2f}%")
        print("="*60)
    else:
        print("\n⚠️ No se encontraron eventos que cumplan los criterios estrictos.")