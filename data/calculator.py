# =============================================================================
# UBICACIÓN: data/calculator.py
# DESCRIPCIÓN: CALCULADORA CIENTÍFICA V19.5 (UPDATED: MACD PREV DATA)
# =============================================================================

import pandas as pd
import pandas_ta as ta 
import numpy as np
import os

class Calculator:
    """
    CALCULADORA CIENTÍFICA (V19.5):
    - Core: Procesa datos para el Brain (Recuperado).
    - Visual: Genera Matriz Dashboard con datos enriquecidos.
    - Feature: Incluye detección de Divergencias RSI (Intacto).
    """
    
    @staticmethod
    def resample_data(df_1m, timeframe):
        """Convierte 1m -> TF Destino."""
        rule_map = {
            '1m': '1min', '2m': '2min', '3m': '3min', '5m': '5min', 
            '15m': '15min', '30m': '30min', '1h': '1h', '4h': '4h', '1d': '1D'
        }
        
        rule = rule_map.get(timeframe)
        if not rule: return None
        
        agg_dict = {
            'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last',
            'volume': 'sum', 'timestamp': 'first'
        }
        
        try:
            df_resampled = df_1m.resample(rule).agg(agg_dict).dropna()
            return df_resampled
        except Exception:
            return None

    @staticmethod
    def agregar_indicadores(df):
        """[CORE] Indicadores para la ESTRATEGIA (Brain). NO BORRAR."""
        df = df.copy()
        
        # RSI (14)
        delta = df['close'].diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        rs = gain / loss
        rs = rs.replace([float('inf'), -float('inf')], 0).fillna(0)
        df['rsi'] = 100 - (100 / (1 + rs))
        
        # EMAs
        df['ema_9'] = df['close'].ewm(span=9, adjust=False).mean()
        df['ema_21'] = df['close'].ewm(span=21, adjust=False).mean()
        df['ema_50'] = df['close'].ewm(span=50, adjust=False).mean()
        df['ema_200'] = df['close'].ewm(span=200, adjust=False).mean()
        
        # MACD (12, 26, 9)
        k_fast = df['close'].ewm(span=12, adjust=False).mean()
        k_slow = df['close'].ewm(span=26, adjust=False).mean()
        df['macd'] = k_fast - k_slow
        df['macd_signal'] = df['macd'].ewm(span=9, adjust=False).mean()
        df['macd_hist'] = df['macd'] - df['macd_signal']
        
        df.bfill(inplace=True)
        return df

    # =========================================================================
    # MOTOR DE MATRIZ VISUAL (DASHBOARD)
    # =========================================================================

    @classmethod
    def generar_matriz_dashboard(cls, symbol, data_dir):
        resultados = {}
        tfs_visuales = ['1m', '3m', '5m', '15m', '30m', '1h', '4h', '1d']
        
        file_path = os.path.join(data_dir, f"{symbol}_1m.csv")
        if not os.path.exists(file_path): return {}

        try:
            df_master = pd.read_csv(file_path)
            df_master['datetime'] = pd.to_datetime(df_master['timestamp'], unit='ms')
            df_master.set_index('datetime', inplace=True)
        except: return {}

        for tf in tfs_visuales:
            try:
                # Generamos los TF en memoria (Resampling)
                if tf == '1m':
                    df_tf = df_master.copy()
                else:
                    df_tf = cls.resample_data(df_master, tf)
                
                if df_tf is None or df_tf.empty: continue

                # Calculamos indicadores + Divergencias
                df_ind = cls._calcular_indicadores_visuales_full(df_tf)
                
                # Divergencia (Usamos las ultimas 30 velas)
                div_status = cls._detectar_divergencia(df_ind.tail(30))

                # --- EXTRACCIÓN DE DATOS PARA DASHBOARD ---
                if len(df_ind) < 2:
                    last_row = df_ind.iloc[-1]
                    prev_row = last_row
                else:
                    last_row = df_ind.iloc[-1]
                    prev_row = df_ind.iloc[-2] # Penúltima vela

                resultados[tf] = {
                    'rsi': last_row.get('rsi', 50),
                    'rsi_prev': prev_row.get('rsi', 50),
                    'adx': last_row.get('adx', 0),
                    'macd_hist': last_row.get('macd_hist', 0),
                    'macd_hist_prev': prev_row.get('macd_hist', 0), # <--- NUEVO: Dato MACD Anterior
                    'stoch_k': last_row.get('stoch_k', 50),
                    'bb_width': last_row.get('bb_width', 0),
                    'vol_change': cls._calc_vol_change(df_tf),
                    'vol_val': last_row.get('volume', 0),
                    'trend': cls._calc_trend_score(last_row),
                    'div': div_status 
                }
            except Exception: continue
                
        return resultados

    @staticmethod
    def _calcular_indicadores_visuales_full(df):
        """
        Calcula indicadores visuales de forma robusta.
        """
        df = df.copy()
        
        # 1. RSI
        df.ta.rsi(length=14, append=True)
        if 'RSI_14' in df.columns: df['rsi'] = df['RSI_14']
        
        # 2. MACD
        df.ta.macd(append=True)
        if 'MACDh_12_26_9' in df.columns: df['macd_hist'] = df['MACDh_12_26_9']
        
        # 3. ADX
        try:
            df.ta.adx(length=14, append=True)
            if 'ADX_14' in df.columns: df['adx'] = df['ADX_14']
        except: df['adx'] = 0

        # 4. BOLLINGER BANDS
        try:
            bb = df.ta.bbands(length=20, std=2)
            if bb is not None:
                df = pd.concat([df, bb], axis=1)
                bbb_cols = [c for c in bb.columns if c.startswith('BBB')]
                if bbb_cols:
                    df['bb_width'] = df[bbb_cols[0]]
                else:
                    df['bb_width'] = 0
        except: df['bb_width'] = 0
        
        # 5. Stoch RSI
        try:
            df.ta.stochrsi(length=14, append=True)
            if 'STOCHRSIk_14_14_3_3' in df.columns: df['stoch_k'] = df['STOCHRSIk_14_14_3_3']
        except: df['stoch_k'] = 50

        return df

    @staticmethod
    def _detectar_divergencia(df):
        """
        Detecta divergencias Regulares RSI en las últimas velas.
        Retorna: 'BULL', 'BEAR' o '-'
        (LÓGICA INTACTA - NO TOCAR)
        """
        if len(df) < 15: return '-'
        
        closes = df['close'].values
        if 'rsi' not in df.columns: return '-'
        rsis = df['rsi'].values
        
        def find_pivots(data, order=2):
            pivots_high = []
            pivots_low = []
            for i in range(order, len(data) - order):
                window = data[i-order:i+order+1]
                if data[i] == max(window):
                    pivots_high.append((i, data[i]))
                if data[i] == min(window):
                    pivots_low.append((i, data[i]))
            return pivots_high, pivots_low

        p_highs, p_lows = find_pivots(closes, order=2)
        r_highs, r_lows = find_pivots(rsis, order=2)
        
        if not p_highs or not r_highs: return '-'
        
        # --- BEARISH ---
        if len(p_highs) >= 2 and len(r_highs) >= 2:
            last_ph_idx, last_ph_val = p_highs[-1]
            prev_ph_idx, prev_ph_val = p_highs[-2]
            last_rh_idx, last_rh_val = r_highs[-1]
            prev_rh_idx, prev_rh_val = r_highs[-2]
            
            if (len(closes) - last_ph_idx) < 10:
                if last_ph_val > prev_ph_val and last_rh_val < prev_rh_val:
                    return 'BEAR'

        # --- BULLISH ---
        if len(p_lows) >= 2 and len(r_lows) >= 2:
            last_pl_idx, last_pl_val = p_lows[-1]
            prev_pl_idx, prev_pl_val = p_lows[-2]
            last_rl_idx, last_rl_val = r_lows[-1]
            prev_rl_idx, prev_rl_val = r_lows[-2]
            
            if (len(closes) - last_pl_idx) < 10:
                if last_pl_val < prev_pl_val and last_rl_val > prev_rl_val:
                    return 'BULL'
                    
        return '-'

    @staticmethod
    def _calc_vol_change(df):
        if len(df) < 21: return "EQ"
        try:
            vol_ma = df['volume'].rolling(20).mean().iloc[-1]
            curr_vol = df['volume'].iloc[-1]
            if curr_vol > vol_ma * 1.1: return "UP"
            if curr_vol < vol_ma * 0.9: return "DN"
        except: pass
        return "EQ"

    @staticmethod
    def _calc_trend_score(row):
        macd = row.get('macd_hist', 0)
        rsi = row.get('rsi', 50)
        if macd > 0 and rsi > 45: return 1  # Bullish
        if macd < 0 and rsi < 55: return -1 # Bearish
        return 0