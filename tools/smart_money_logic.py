# =============================================================================
# UBICACIÓN: tools/smart_money_logic.py
# DESCRIPCIÓN: MOTOR LÓGICO SMC INTEGRAL (SNIPER CORE + LEGACY SUPPORT)
# =============================================================================

import pandas as pd
import numpy as np
from scipy.signal import argrelextrema

class SmartMoneyLogic:
    """
    MOTOR LÓGICO INSTITUCIONAL (SMC):
    Integra capacidades de análisis estructural avanzado (Sniper)
    con herramientas clásicas de proyección (Legacy).
    """
    
    def __init__(self, df_dict=None):
        """
        :param df_dict: Diccionario opcional con dataframes {'1d', '4h', '1h', '5m'}
        """
        self.dfs = df_dict if df_dict else {}

    # =========================================================================
    # 1. ANÁLISIS DE ESTRUCTURA (NUEVO - FASE 1: CONTEXTO)
    # =========================================================================
    
    def analizar_estructura_macro(self, df_daily):
        """
        Determina la tendencia mayor y puntos de liquidez externa (Diario).
        Retorna: 'BULLISH', 'BEARISH' o 'RANGING' y los puntos clave.
        """
        if df_daily is None or df_daily.empty: return None

        # Detectar Pivotes (Swings)
        highs, lows = self._encontrar_pivotes(df_daily, window=3)
        
        if highs.empty or lows.empty: return None

        last_high = highs.iloc[-1]
        prev_high = highs.iloc[-2] if len(highs) > 1 else last_high
        
        last_low = lows.iloc[-1]
        prev_low = lows.iloc[-2] if len(lows) > 1 else last_low
        
        # Determinar Tendencia por Secuencia
        trend = 'RANGING'
        if last_high['high'] > prev_high['high'] and last_low['low'] > prev_low['low']:
            trend = 'BULLISH'
        elif last_high['high'] < prev_high['high'] and last_low['low'] < prev_low['low']:
            trend = 'BEARISH'
            
        return {
            'trend': trend,
            'external_liquidity_high': last_high['high'], # Posible TP2 (Buyside Liq)
            'external_liquidity_low': last_low['low'],    # Posible TP2 (Sellside Liq)
            'last_swing_ts': last_high.name if trend == 'BULLISH' else last_low.name
        }

    def detectar_bos_o_sweep(self, df, nivel_clave, tipo='HIGH'):
        """
        Valida si una ruptura es BOS (Cuerpo) o SWEEP (Mecha).
        :param tipo: 'HIGH' (resistencia) o 'LOW' (soporte).
        """
        # Analizamos las últimas 3 velas para ver la ruptura
        last_candles = df.iloc[-3:]
        
        for _, row in last_candles.iterrows():
            cuerpo_max = max(row['open'], row['close'])
            cuerpo_min = min(row['open'], row['close'])
            
            if tipo == 'HIGH':
                # Si rompió con mecha pero cerró abajo -> SWEEP (Trampa)
                if row['high'] > nivel_clave and row['close'] < nivel_clave:
                    return 'SWEEP'
                # Si cerró arriba con cuerpo -> BOS (Continuación)
                if row['close'] > nivel_clave:
                    return 'BOS'
                    
            elif tipo == 'LOW':
                # Si rompió con mecha pero cerró arriba -> SWEEP (Trampa)
                if row['low'] < nivel_clave and row['close'] > nivel_clave:
                    return 'SWEEP'
                # Si cerró abajo con cuerpo -> BOS (Continuación)
                if row['close'] < nivel_clave:
                    return 'BOS'
                    
        return 'NONE'

    # =========================================================================
    # 2. ZONAS DE INTERÉS (NUEVO - FASE 2: TRAMPA)
    # =========================================================================

    def buscar_order_block(self, df_context, tendencia_macro):
        """
        Busca el OB válido más reciente en 1H/4H.
        Lógica: 
        - Alcista: Última vela BAJISTA (roja) antes del impulso que rompió estructura.
        - Bajista: Última vela ALCISTA (verde) antes del impulso.
        Filtro Adicional: Debe tener un FVG generado inmediatamente después.
        """
        # Simplificación algorítmica: Buscamos velas con cuerpo contrario al movimiento fuerte
        obs = []
        lookback = 50 # Mirar 50 velas atrás
        
        subset = df_context.iloc[-lookback:].copy()
        
        # Calcular FVG en todo el subset primero
        fvgs = self.detectar_ineficiencias(subset)
        
        for i in range(len(subset) - 3):
            # Iteramos buscando la vela origen
            curr = subset.iloc[i]
            next_1 = subset.iloc[i+1]
            
            # --- CASO ALCISTA (Buscamos Venta Institucional previa a la subida) ---
            if tendencia_macro == 'BULLISH':
                # Vela actual es roja (Close < Open)
                if curr['close'] < curr['open']:
                    # La siguiente vela es verde explosiva (Enulfing o fuerte)
                    if next_1['close'] > curr['high']:
                        # Verificar si dejó FVG
                        has_fvg = any(f['index'] == i+1 for f in fvgs if f['type'] == 'BULLISH')
                        if has_fvg:
                            # Verificar que NO ha sido mitigado (Precio no ha vuelto a tocar el High de esa vela roja)
                            future_prices = subset.iloc[i+2:]['low']
                            mitigated = any(future_prices <= curr['high'])
                            
                            if not mitigated:
                                obs.append({
                                    'type': 'BULLISH_OB',
                                    'top': curr['high'],
                                    'bottom': curr['low'],
                                    'timestamp': curr.name,
                                    'index': i
                                })

            # --- CASO BAJISTA (Buscamos Compra Institucional previa a la bajada) ---
            elif tendencia_macro == 'BEARISH':
                # Vela actual es verde (Close > Open)
                if curr['close'] > curr['open']:
                    # La siguiente vela es roja explosiva
                    if next_1['close'] < curr['low']:
                        # Verificar si dejó FVG
                        has_fvg = any(f['index'] == i+1 for f in fvgs if f['type'] == 'BEARISH')
                        if has_fvg:
                            # Verificar NO mitigado
                            future_prices = subset.iloc[i+2:]['high']
                            mitigated = any(future_prices >= curr['low'])
                            
                            if not mitigated:
                                obs.append({
                                    'type': 'BEARISH_OB',
                                    'top': curr['high'],
                                    'bottom': curr['low'],
                                    'timestamp': curr.name,
                                    'index': i
                                })
        
        # Retornamos el OB más reciente no mitigado
        if obs:
            return obs[-1]
        return None

    def detectar_ineficiencias(self, df):
        """
        Detecta Fair Value Gaps (FVG).
        Regla: Hueco entre la mecha de la Vela 1 y la mecha de la Vela 3.
        """
        fvgs = []
        for i in range(1, len(df) - 1):
            prev_candle = df.iloc[i-1] # Vela 1
            curr_candle = df.iloc[i]   # Vela 2 (La del movimiento)
            next_candle = df.iloc[i+1] # Vela 3
            
            # FVG ALCISTA (Hueco entre High de Vela 1 y Low de Vela 3)
            if prev_candle['high'] < next_candle['low']:
                fvgs.append({
                    'type': 'BULLISH',
                    'top': next_candle['low'],
                    'bottom': prev_candle['high'],
                    'index': i,
                    'timestamp': curr_candle.name
                })
                
            # FVG BAJISTA (Hueco entre Low de Vela 1 y High de Vela 3)
            if prev_candle['low'] > next_candle['high']:
                fvgs.append({
                    'type': 'BEARISH',
                    'top': prev_candle['low'],
                    'bottom': next_candle['high'],
                    'index': i,
                    'timestamp': curr_candle.name
                })
        return fvgs

    # =========================================================================
    # 3. CONFIRMACIÓN MICRO (NUEVO - FASE 3: CONFIRMACIÓN)
    # =========================================================================
    
    def detectar_choch_confirmacion(self, df_5m, direccion_esperada):
        """
        Busca Cambio de Carácter (ChoCh) en 5m.
        :param direccion_esperada: 'LONG' (buscamos romper al alza) o 'SHORT'.
        """
        if df_5m is None or len(df_5m) < 20: return None
        
        # Obtener últimos pivotes en 5m
        highs, lows = self._encontrar_pivotes(df_5m, window=2) # Ventana más chica para scalping
        
        current_price = df_5m.iloc[-1]['close']
        
        if direccion_esperada == 'LONG':
            # Buscamos que el precio rompa el ÚLTIMO High válido (Lower High previo)
            if highs.empty: return None
            last_swing_high = highs.iloc[-1]['high']
            
            # Validación de ChoCh: Cierre por encima del último alto
            if current_price > last_swing_high:
                # Retornar el FVG creado en la ruptura para la entrada
                fvgs_recent = self.detectar_ineficiencias(df_5m.iloc[-5:])
                entry_fvg = [f for f in fvgs_recent if f['type'] == 'BULLISH']
                
                entry_price = entry_fvg[-1]['top'] if entry_fvg else current_price
                return {'confirmed': True, 'entry_price': entry_price, 'sl_ref': lows.iloc[-1]['low']}
                
        elif direccion_esperada == 'SHORT':
            # Buscamos que el precio rompa el ÚLTIMO Low válido (Higher Low previo)
            if lows.empty: return None
            last_swing_low = lows.iloc[-1]['low']
            
            if current_price < last_swing_low:
                fvgs_recent = self.detectar_ineficiencias(df_5m.iloc[-5:])
                entry_fvg = [f for f in fvgs_recent if f['type'] == 'BEARISH']
                
                entry_price = entry_fvg[-1]['bottom'] if entry_fvg else current_price
                return {'confirmed': True, 'entry_price': entry_price, 'sl_ref': highs.iloc[-1]['high']}
                
        return None

    # =========================================================================
    # 4. UTILIARIOS INTERNOS (NUEVO)
    # =========================================================================

    def _encontrar_pivotes(self, df, window=3):
        """Detecta máximos y mínimos locales."""
        df = df.copy()
        df['is_high'] = False
        df['is_low'] = False
        
        high_idx = argrelextrema(df['high'].values, np.greater, order=window)[0]
        low_idx = argrelextrema(df['low'].values, np.less, order=window)[0]
        
        df.iloc[high_idx, df.columns.get_loc('is_high')] = True
        df.iloc[low_idx, df.columns.get_loc('is_low')] = True
        
        return df[df['is_high']], df[df['is_low']]

    def validar_premium_discount(self, precio, rango_high, rango_low, intencion):
        """
        Filtro Premium/Discount.
        """
        mid_point = (rango_high + rango_low) / 2
        
        if intencion == 'BUY':
            return precio < mid_point # Zona de Descuento
        elif intencion == 'SELL':
            return precio > mid_point # Zona Premium
        return False

    # =========================================================================
    # 5. MÉTODOS LEGACY (PRESERVADOS - REGLA DE ORO #1)
    # =========================================================================

    @staticmethod
    def proyectar_target_fibonacci(swing_high, swing_low, trend_direction):
        """
        Calcula objetivos basados en extensiones de Fibonacci (1.618 y 2.618).
        Retorna: tp1, tp2, tp3
        """
        # Calcular la altura del impulso previo
        rango = abs(swing_high - swing_low)
        
        if rango == 0: return None
        
        if trend_direction == 'LONG':
            # Proyección hacia arriba desde el Swing High (Ruptura)
            tp1 = swing_high + (rango * 1.0)   # 100% Extensión (Movimiento medido)
            tp2 = swing_high + (rango * 1.618) # Golden Ratio
            tp3 = swing_high + (rango * 2.618) # Runner
            
        else: # SHORT
            # Proyección hacia abajo desde el Swing Low (Ruptura)
            tp1 = swing_low - (rango * 1.0)
            tp2 = swing_low - (rango * 1.618)
            tp3 = swing_low - (rango * 2.618)
            
        return {'tp1': tp1, 'tp2': tp2, 'tp3': tp3}

    @staticmethod
    def validar_fvg_con_obv(df_slice, fvg_type):
        """
        Verifica si el OBV apoya la dirección del FVG.
        """
        if 'obv' not in df_slice.columns: return False # Protección por si no hay OBV
        if len(df_slice) < 5: return False
        
        obv_start = df_slice.iloc[0]['obv']
        obv_end = df_slice.iloc[-1]['obv']
        
        if fvg_type == 'BULLISH':
            return obv_end > obv_start 
        else:
            return obv_end < obv_start