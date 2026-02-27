# =============================================================================
# UBICACIÓN: logic/smc_strategy.py
# DESCRIPCIÓN: COORDINADOR ESTRATÉGICO SMC (SNIPER MODE) V1.0
# =============================================================================

from tools.smart_money_logic import SmartMoneyLogic
from datetime import datetime, time
import pandas as pd

class SMCStrategy:
    """
    COORDINADOR ESTRATÉGICO SMC (SNIPER):
    Orquesta la lógica 'Top-Down' definida en el Plan de Trading Institucional:
    1. FASE 1: Contexto (1D) -> Identificar Tendencia Mayor.
    2. FASE 2: Trampa (4H/1H) -> Identificar Order Blocks & Zonas Premium/Discount.
    3. FASE 3: Confirmación (5m) -> Esperar ChoCh y Entrada en FVG.
    """
    def __init__(self, logger=None):
        self.sml = SmartMoneyLogic()
        self.log = logger
        # Definición de Killzones (Horarios Operativos)
        # NOTA: Estos horarios asumen la hora del servidor de datos (UTC usualmente).
        # Se pueden ajustar en el futuro desde Config.
        self.KZ_LONDON = (time(2, 0), time(5, 0))   # 02:00 - 05:00
        self.KZ_NY = (time(8, 0), time(11, 0))      # 08:00 - 11:00

    def analizar_mercado_smc(self, data_map):
        """
        Punto de entrada principal.
        Requiere en data_map: '1d', '4h', '1h', '5m'.
        Retorna: Diccionario de Señal o None.
        """
        # 0. VALIDACIÓN DE DATOS
        # El Sniper necesita todo el mapa. Si falta algo, no dispara.
        required = ['1d', '4h', '1h', '5m']
        if not all(k in data_map for k in required):
            # Es normal al inicio si main.py aún no descarga 1d/5m
            return None

        # 1. FILTRO HORARIO (KILLZONES)
        # Obtenemos la hora de la vela más reciente de 5m
        last_candle_5m = data_map['5m'].iloc[-1]
        timestamp_obj = self._obtener_hora(last_candle_5m.name)
        
        if not self._es_killzone(timestamp_obj):
            return None # Fuera de horario, el Sniper descansa.

        # 2. FASE 1: EL CONTEXTO (1D)
        # Analizamos la estructura macro
        estructura_macro = self.sml.analizar_estructura_macro(data_map['1d'])
        
        if not estructura_macro or estructura_macro['trend'] == 'RANGING':
            return None # Sin tendencia clara, no operamos.

        trend_dir = estructura_macro['trend'] # 'BULLISH' o 'BEARISH'
        
        # 3. FASE 2: LA TRAMPA (4H/1H)
        # Buscamos Order Blocks en 1H alineados con la tendencia diaria
        # (Usamos 1H para precisión, 4H es el contexto implícito)
        
        ob_h1 = self.sml.buscar_order_block(data_map['1h'], trend_dir)
        
        if not ob_h1:
            return None # No hay zona de interés clara

        # Verificación: ¿El precio actual ha llegado a la zona (OB)?
        precio_actual = data_map['5m'].iloc[-1]['close']
        en_zona = self._precio_en_zona(precio_actual, ob_h1)

        if not en_zona:
            # Estamos vigilando, pero el precio aún no llega a la mira.
            return None 

        # 4. FASE 3: LA CONFIRMACIÓN (5m)
        # El precio está en el OB de 1H. Buscamos el ChoCh en 5m.
        
        # Definir dirección de entrada:
        # Si la tendencia es ALCISTA, esperamos que el precio baje al OB y rompa arriba (LONG).
        direccion_entrada = 'LONG' if trend_dir == 'BULLISH' else 'SHORT'
        
        confirmacion = self.sml.detectar_choch_confirmacion(data_map['5m'], direccion_entrada)
        
        if confirmacion and confirmacion['confirmed']:
            # ¡GATILLO ACTIVADO!
            signal = {
                'strategy': 'SMC_SNIPER',
                'signal': direccion_entrada,
                'mode': 'INSTITUTIONAL_ENTRY',
                'price': confirmacion['entry_price'],  # Precio ideal (Limit en FVG)
                'sl_ref': confirmacion['sl_ref'],      # Referencia para el SL (Estructural)
                'timestamp': timestamp_obj,
                'confidence': 1.0,
                'context': {
                    'trend_daily': trend_dir,
                    'ob_origin': ob_h1['timestamp'],
                    'ob_type': ob_h1['type']
                }
            }
            
            if self.log: 
                self.log.registrar_actividad(
                    "SMC", 
                    f"🎯 SNIPER SHOT DETECTADO: {direccion_entrada} @ {confirmacion['entry_price']} "
                    f"(Contexto: {trend_dir}, Zona: {ob_h1['type']})"
                )
            
            return signal

        return None

    # =========================================================================
    # UTILIARIOS INTERNOS
    # =========================================================================

    def _obtener_hora(self, timestamp_val):
        """Convierte index o timestamp a objeto time/datetime."""
        try:
            if isinstance(timestamp_val, (int, float)):
                return datetime.fromtimestamp(timestamp_val / 1000)
            return timestamp_val # Asumimos que ya es datetime si es Pandas Index
        except:
            return datetime.now()

    def _es_killzone(self, dt_obj):
        """Verifica si la hora actual está dentro de London o NY."""
        t = dt_obj.time()
        
        in_london = self.KZ_LONDON[0] <= t <= self.KZ_LONDON[1]
        in_ny = self.KZ_NY[0] <= t <= self.KZ_NY[1]
        
        return in_london or in_ny

    def _precio_en_zona(self, precio, ob):
        """
        Valida si el precio está interactuando con el Order Block.
        Permitimos que esté dentro del rango o tocándolo.
        """
        # OB Bullish: Top es la entrada, Bottom es el límite.
        # OB Bearish: Bottom es la entrada, Top es el límite.
        # Simplemente verificamos si está dentro del rectángulo vertical.
        return ob['bottom'] <= precio <= ob['top']