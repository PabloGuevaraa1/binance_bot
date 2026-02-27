# =============================================================================
# UBICACIÓN: data/historical_manager.py
# DESCRIPCIÓN: GESTOR HISTÓRICO V18.6 (AUTO-HEALING & SYNC CHECK)
# =============================================================================

import pandas as pd
import os
import time
from config.config import Config
from tools.fvg_scanner import FVGScanner
from tools.data_seeder import DataSeeder

class HistoricalManager:
    """
    GESTOR DE DATOS HISTÓRICOS (V18.6):
    - Supervisa el archivo MAESTRO (1m).
    - Detecta DESFASES entre el Maestro y los Derivados.
    - Fuerza la regeneración si el bot estuvo apagado, incluso si se actualizó manual.
    """
    def __init__(self, api_manager, logger):
        self.api = api_manager
        self.log = logger
        self.base_dir = Config.DIR_DATA
        self.fvg_scanner = FVGScanner()
        
        # Inicializamos el motor de siembra
        self.seeder = DataSeeder(api_manager)
        
        self.master_tf = '1m'
        # Lista completa para obligar al sistema a mantener todo sincronizado
        self.target_tfs = ['2m', '3m', '5m', '15m', '30m', '1h', '4h', '1d']

    def sincronizar_infraestructura_datos(self):
        """
        Orquesta la actualización inteligente.
        """
        self.log.registrar_actividad("DATA", "🔍 Verificando integridad de datos...")

        # 1. SINCRONIZACIÓN DEL MAESTRO (1m)
        # Intenta bajar lo nuevo de Binance.
        hubo_descarga_nueva = self._sincronizar_maestro()
        
        # 2. DIAGNÓSTICO DE SALUD
        faltan_archivos = not self._verificar_derivados_existen()
        hay_desfase = self._verificar_desfase_temporal()

        # 3. DECISIÓN DE REGENERACIÓN
        # Si descargamos data, O faltan archivos, O los archivos son viejos (desfase) -> REGENERAR
        if hubo_descarga_nueva or faltan_archivos or hay_desfase:
            razon = "Data Nueva" if hubo_descarga_nueva else ("Archivos Faltantes" if faltan_archivos else "Desfase Detectado")
            self.log.registrar_actividad("DATA", f"🔄 Regenerando multitemporalidad. Causa: {razon}")
            
            self.seeder.sembrar_datos()
            
            self.log.registrar_actividad("DATA", "✅ Infraestructura regenerada y sincronizada.")
        else:
            self.log.registrar_actividad("DATA", "✅ Datos al día. No se requiere regeneración.")

    def _sincronizar_maestro(self):
        """Descarga incremental para el archivo 1m."""
        path = os.path.join(self.base_dir, f"{Config.SYMBOL}_{self.master_tf}.csv")
        
        # A. Si no existe, descarga inicial
        if not os.path.exists(path):
            self.log.registrar_actividad("DATA", "⚠️ Maestro 1m no encontrado. Iniciando descarga base...")
            data = self._descargar_bloque(limit=1500) 
            if data:
                df = pd.DataFrame(data)
                self._guardar_csv(df, self.master_tf)
                return True
            return False
            
        # B. Si existe, Append
        try:
            df_actual = pd.read_csv(path)
            if df_actual.empty: return False

            last_ts = int(df_actual['timestamp'].iloc[-1])
            
            # Descargar desde last_ts + 1ms
            nuevas_velas = self._descargar_desde(last_ts + 1)
            
            if nuevas_velas and len(nuevas_velas) > 0:
                df_nuevo = pd.DataFrame(nuevas_velas)
                df_total = pd.concat([df_actual, df_nuevo]).drop_duplicates(subset='timestamp', keep='last')
                self._guardar_csv(df_total, self.master_tf)
                self.log.registrar_actividad("DATA", f"📥 Maestro actualizado (+{len(nuevas_velas)} velas).")
                return True
            
            return False # Maestro ya estaba al día
            
        except Exception as e:
            self.log.registrar_error("DATA", f"Corrupción en Maestro, se intentará regenerar: {e}")
            return False

    def _verificar_desfase_temporal(self):
        """
        Compara el timestamp final del Maestro (1m) con el de 1h.
        Si 1m es más nuevo que 1h, significa que los derivados están viejos.
        """
        try:
            path_master = os.path.join(self.base_dir, f"{Config.SYMBOL}_1m.csv")
            path_check = os.path.join(self.base_dir, f"{Config.SYMBOL}_1h.csv")
            
            if not os.path.exists(path_master) or not os.path.exists(path_check):
                return True # Si no existen, asumimos desfase para forzar creación
            
            # Leer solo la última fila (o footer) para ser rápido
            df_m = pd.read_csv(path_master)
            df_c = pd.read_csv(path_check)
            
            if df_m.empty or df_c.empty: return True

            ts_master = int(df_m['timestamp'].iloc[-1])
            ts_check = int(df_c['timestamp'].iloc[-1])
            
            # Si el maestro le lleva más de 1 hora (3600000 ms) de ventaja al derivado
            if (ts_master - ts_check) > 3600000:
                return True # HAY DESFASE
            
            return False
        except:
            return True # Ante la duda, regenerar

    def _descargar_bloque(self, limit=1000):
        try:
            klines = self.api.client.klines(symbol=Config.SYMBOL, interval=self.master_tf, limit=limit)
            return self._formatear_klines(klines)
        except: return []

    def _descargar_desde(self, start_ts):
        try:
            # Bajamos un bloque seguro
            klines = self.api.client.klines(
                symbol=Config.SYMBOL,
                interval=self.master_tf,
                startTime=int(start_ts),
                limit=1000
            )
            return self._formatear_klines(klines)
        except: return []

    def _formatear_klines(self, klines):
        clean = []
        for k in klines:
            clean.append({
                'timestamp': int(k[0]),
                'open': float(k[1]), 'high': float(k[2]),
                'low': float(k[3]), 'close': float(k[4]),
                'volume': float(k[5])
            })
        return clean

    def _guardar_csv(self, df, tf):
        path = os.path.join(self.base_dir, f"{Config.SYMBOL}_{tf}.csv")
        cols_base = ['timestamp', 'open', 'high', 'low', 'close', 'volume']
        cols = cols_base + [c for c in df.columns if c not in cols_base and c != 'datetime']
        df[cols].to_csv(path, index=False)

    def _verificar_derivados_existen(self):
        for tf in self.target_tfs:
            path = os.path.join(self.base_dir, f"{Config.SYMBOL}_{tf}.csv")
            if not os.path.exists(path): return False 
        return True

    def obtener_dataframe_cache(self, tf):
        path = os.path.join(self.base_dir, f"{Config.SYMBOL}_{tf}.csv")
        if os.path.exists(path):
            try:
                df = pd.read_csv(path)
                if 'timestamp' in df.columns:
                    df['datetime'] = pd.to_datetime(df['timestamp'], unit='ms')
                    df.set_index('datetime', inplace=True, drop=False)
                return df
            except: pass
        return pd.DataFrame()