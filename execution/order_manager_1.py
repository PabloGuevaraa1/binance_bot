# =============================================================================
# UBICACIÓN: execution/order_manager.py
# DESCRIPCIÓN: ORDER MANAGER V20.0 (CLIENT-ID RESCUE PROTOCOL)
# =============================================================================

import time
import math
import uuid
from execution.director import BinanceOrderDirector

class OrderManager:
    """
    ORDER MANAGER V20.0:
    - Protocolo de Rescate (Opción B): Usa newClientOrderId para verificar
      si una orden se ejecutó tras un fallo de red o timeout.
    - Elimina falsos negativos que dejaban posiciones sin SL.
    """
    def __init__(self, config, api_manager, logger, financials):
        self.cfg = config
        self.api = api_manager
        self.log = logger
        self.fin = financials
        self.director = BinanceOrderDirector(config)
        self.sec = config.ExecutionConfig
        
        self.qty_precision = 1     
        self.price_precision = 2   
        self.min_qty = 0.1         
        self._calibrar_precision_con_exchange()

    def _calibrar_precision_con_exchange(self):
        try:
            info = self.api.client.exchange_info()
            for symbol_data in info['symbols']:
                if symbol_data['symbol'] == self.cfg.SYMBOL:
                    for f in symbol_data['filters']:
                        if f['filterType'] == 'LOT_SIZE':
                            step = float(f['stepSize'])
                            self.qty_precision = int(round(-math.log(step, 10), 0))
                            self.min_qty = float(f['minQty'])
                        if f['filterType'] == 'PRICE_FILTER':
                            tick = float(f['tickSize'])
                            self.price_precision = int(round(-math.log(tick, 10), 0))
                    break
        except Exception: pass

    def _blindar_float(self, value, precision):
        try:
            factor = 10 ** precision
            return math.floor(value * factor) / factor
        except: return value

    def _leer_datos_posicion(self, symbol):
        try:
            raw = self.api.get_position_info(symbol)
            if not raw: return None
            if isinstance(raw, list):
                for p in raw:
                    if p.get('symbol') == symbol: return p
                return raw[0] if len(raw) > 0 else None
            return raw
        except: return None

    def ejecutar_estrategia(self, plan):
        symbol = plan['symbol']
        side = plan['side']
        
        # --- PASO 0: GENERACIÓN DE ID ÚNICO (BLINDAJE) ---
        # Creamos un ID único para esta orden antes de enviarla.
        # Si la red falla, usaremos este ID para preguntar "¿Te llegó?"
        client_oid = f"G_{str(uuid.uuid4())[:20].replace('-','')}"
        
        # --- PASO 1: ENTRADA ---
        raw_qty = float(plan['qty'])
        qty_blindada = self._blindar_float(raw_qty, self.qty_precision)
        
        if qty_blindada < self.min_qty:
            self.log.registrar_error("OM", f"Cantidad {qty_blindada} menor al mínimo ({self.min_qty})")
            return False, None
            
        plan['qty'] = qty_blindada
        payload_entrada = self.director.construir_entrada(plan)
        
        # Inyectamos el ID Único en el payload
        payload_entrada['newClientOrderId'] = client_oid
        
        ok_entry, resp_entry = self.api.execute_generic_order(payload_entrada)

        if not ok_entry:
            self.log.registrar_error("OM", f"⚠️ Fallo inicial API ({resp_entry}). Iniciando Protocolo de Rescate...")
            
            # --- PROTOCOLO DE RESCATE (Opción B) ---
            # Verificamos si la orden realmente entró a pesar del error de red
            rescued_order = self._rescate_orden_por_client_id(symbol, client_oid)
            
            if rescued_order:
                self.log.registrar_actividad("OM", f"✅ ORDEN RESCATADA exitosamente: {rescued_order['orderId']}")
                ok_entry = True
                resp_entry = rescued_order
            else:
                self.log.registrar_error("OM", f"❌ Fallo Confirmado: La orden {client_oid} no existe o no se pudo verificar.")
                return False, None
            
        order_id = resp_entry['orderId']
        self.log.registrar_actividad("OM", f"⏳ Orden enviada ({order_id}). Esperando fill...")
        
        # --- PASO 2 & 3: VERIFICACIÓN ---
        fill_price, filled_qty = self._esperar_llenado_y_verificar_posicion(symbol, order_id, side)
        
        if fill_price == 0:
            self.log.registrar_error("OM", "⚠️ Posición no detectada tras orden (Fill timeout). Cancelando...")
            self.api.cancel_order(symbol, order_id)
            return False, None

        plan['entry_price'] = fill_price
        plan['qty'] = filled_qty 
        self.log.registrar_actividad("OM", f"✅ POSICIÓN CONFIRMADA @ {fill_price}")

        # --- PASO 4: STOP LOSS ---
        sl_id = self._colocar_sl_seguro(symbol, side, plan['sl_price'])
        if not sl_id:
            self.log.registrar_error("OM", "🚨 CRÍTICO: FALLO SL. CERRANDO POSICIÓN.")
            self.cerrar_posicion(symbol, "EMERGENCY_SL_FAIL")
            return False, None

        # --- PASO 5: TAKE PROFITS (HEDGE MODE COMPATIBLE) ---
        tp_ids = []
        if 'tp_map' in plan:
            self.log.registrar_actividad("OM", f"⚙️ Configurando {len(plan['tp_map'])} TPs...")
            
            for tp in plan['tp_map']:
                tp_qty = self._blindar_float(filled_qty * tp['qty_pct'], self.qty_precision)
                
                if tp_qty < self.min_qty:
                    continue

                tp_payload = self.director.construir_take_profit_limit(
                    symbol, side, tp_qty, tp['price_target']
                )
                
                # PARCHE HEDGE MODE
                if 'reduceOnly' in tp_payload: del tp_payload['reduceOnly']
                tp_payload['positionSide'] = side 

                # Reintentos
                tp_placed = False
                for i in range(2): 
                    ok_tp, resp_tp = self.api.execute_generic_order(tp_payload)
                    if ok_tp:
                        tp_ids.append(resp_tp['orderId'])
                        self.fin.registrar_orden_en_libro(resp_tp)
                        self.log.registrar_actividad("OM", f"💎 TP {tp['id']} Colocado: {tp_qty} @ {tp['price_target']}")
                        tp_placed = True
                        break
                    else:
                        self.log.registrar_error("OM", f"⚠️ Rechazo TP {tp['id']}: {resp_tp}")
                        time.sleep(0.5)
                
                if not tp_placed:
                    self.log.registrar_error("OM", f"❌ ERROR FINAL: No se pudo colocar TP {tp['id']}")

        # --- PASO 6: REGISTRO ---
        estado_tps = "HARD_TPS_OK" if len(tp_ids) > 0 else "NO_TPS_PLACED"
        paquete_completo = {
            'id': client_oid, # Usamos el ClientID como ID interno también
            'symbol': symbol, 'side': side,
            'entry_price': fill_price, 'qty': filled_qty,
            'sl_price': plan['sl_price'], 'sl_order_id': sl_id,
            'tp_order_ids': tp_ids, 'strategy': plan['strategy'], 'mode': plan.get('mode', 'UNKNOWN')
        }
        self._registrar_en_csv(paquete_completo, estado_tps)
        return True, paquete_completo

    def _rescate_orden_por_client_id(self, symbol, client_oid):
        """
        Intenta recuperar una orden perdida consultando a Binance por su ClientID.
        """
        for i in range(self.sec.VERIFY_TIMEOUT_RETRIES):
            try:
                # Consulta Directa usando el ID que nosotros generamos
                # Si la orden existe, Binance la devolverá.
                order = self.api.client.get_order(symbol=symbol, origClientOrderId=client_oid)
                
                # Si llegamos aquí, la orden EXISTE en Binance
                status = order['status']
                if status in ['NEW', 'PARTIALLY_FILLED', 'FILLED']:
                    self.log.registrar_actividad("OM", f"🔧 Orden {client_oid} encontrada con estado: {status}")
                    return order
                else:
                    self.log.registrar_error("OM", f"⚠️ Orden {client_oid} existe pero está {status} (No válida).")
                    return None
                
            except Exception as e:
                error_msg = str(e)
                # Error -2013: "Order does not exist". 
                # Esto es BUENO en este contexto: Confirma que el fallo inicial fue real y NO se abrió posición.
                if "-2013" in error_msg:
                    self.log.registrar_actividad("OM", f"ℹ️ Verificado: Orden {client_oid} no llegó al mercado.")
                    return None
                
                # Otros errores (Timeout, Red, etc): Reintentamos
                self.log.registrar_error("OM", f"⚠️ Error verificando rescate ({i+1}/{self.sec.VERIFY_TIMEOUT_RETRIES}): {error_msg}")
                time.sleep(self.sec.VERIFY_TIMEOUT_DELAY)
        
        # Si agotamos intentos y no sabemos nada, asumimos fallo por seguridad
        return None

    def actualizar_stop_loss(self, symbol, side, new_sl_price):
        new_id = self._colocar_sl_seguro(symbol, side, new_sl_price)
        if new_id:
            active, _, old_id = self.fin.verificar_si_tiene_sl_local(side)
            if active and str(old_id) != str(new_id):
                self.api.cancel_order(symbol, old_id)
                self.fin.eliminar_orden_del_libro(old_id)
            return new_id
        return None

    def _colocar_sl_seguro(self, symbol, side, price):
        price = round(float(price), self.price_precision)
        payload = self.director.construir_stop_loss(symbol, side, price)
        if 'reduceOnly' in payload: del payload['reduceOnly']
        payload['positionSide'] = side

        for i in range(self.sec.MAX_RETRIES_SL):
            ok, resp = self.api.execute_generic_order(payload)
            if ok:
                self.fin.registrar_orden_en_libro(resp)
                self.log.registrar_actividad("OM", f"🛡️ SL Protegido @ {price}")
                return resp['orderId']
            time.sleep(self.sec.RETRY_DELAY)
        return None

    def cerrar_posicion(self, symbol, reason="EXIT"):
        self.api.cancel_all_open_orders(symbol)
        self.fin.sincronizar_libro_con_api()
        try:
            p_data = self._leer_datos_posicion(symbol)
            if p_data and float(p_data['positionAmt']) != 0:
                amt = float(p_data['positionAmt'])
                side = 'LONG' if amt > 0 else 'SHORT'
                close_side = 'SELL' if side == 'LONG' else 'BUY'
                qty = abs(amt)
                self.api.place_market_order(symbol, close_side, qty, position_side=side)
                self.log.registrar_actividad("OM", f"🏳️ Cierre Total ({reason})")
                return True
        except: return False
        return False

    def reducir_posicion(self, symbol, qty, reason="PARTIAL"):
        try:
            final_qty = self._blindar_float(qty, self.qty_precision)
            p_data = self._leer_datos_posicion(symbol)
            if not p_data: return False
            amt = float(p_data['positionAmt'])
            if amt == 0: return False

            side = 'LONG' if amt > 0 else 'SHORT'
            close_side = 'SELL' if side == 'LONG' else 'BUY'
            
            self.api.place_market_order(symbol, close_side, final_qty, position_side=side, reduce_only=False)
            return True
        except: return False

    def _esperar_llenado_y_verificar_posicion(self, symbol, order_id, side):
        for i in range(15):
            try:
                order = self.api.client.query_order(symbol=symbol, orderId=order_id)
                if order['status'] == 'FILLED':
                    return float(order['avgPrice']), float(order['executedQty'])
            except: pass
            time.sleep(0.5)
        return 0, 0

    def _registrar_en_csv(self, p, tp_status="HARD_TPS"):
        try:
            line = f"{p['id']},{p.get('timestamp', '')},{p['strategy']},{p['side']},{p['entry_price']},{p['qty']},{p['sl_price']},{p['sl_order_id']},{tp_status},OPEN\n"
            with open(self.cfg.FILE_LOG_ORDERS, 'a') as f: f.write(line)
        except: pass

    def cancelar_orden_especifica(self, symbol, order_id, motivo="MANUAL"):
        try:
            self.api.cancel_order(symbol, order_id)
            self.fin.eliminar_orden_del_libro(order_id)
            self.log.registrar_actividad("OM", f"🗑️ Orden {order_id} cancelada ({motivo}).")
            return True
        except Exception as e:
            self.log.registrar_error("OM", f"Fallo cancelando {order_id}: {e}")
            return False

    def consultar_libro_local(self):
        return self.fin.libro_ordenes_local