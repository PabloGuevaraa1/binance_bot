# =============================================================================
# UBICACIÓN: logic/shooter.py
# DESCRIPCIÓN: SHOOTER V19.8 (SMC PARAMETRIZADO)
# =============================================================================

from config.config import Config

class Shooter:
    """
    SHOOTER TRÍADA V19.8:
    - Lógica GAMMA: Control por "Unidades de Riesgo" (Smart Risk).
    - Lógica SHADOW: Preservada (Grid Spacing).
    - Lógica SWING: Preservada.
    - Lógica SMC: Parametrizada vía Config (Riesgo Fijo + Ratios R:R).
    """
    def __init__(self, order_manager, financials):
        self.cfg = Config
        self.om = order_manager
        self.fin = financials 
        # Memoria temporal para evitar duplicados en el mismo milisegundo
        self.memory = {}
        
        try:
            from logs.system_logger import SystemLogger
            self.log = SystemLogger()
        except: self.log = None

    def _log(self, msg):
        if self.log: self.log.registrar_actividad("SHOOTER", msg)
        else: print(f"[SHOOTER] {msg}")

    def validar_y_crear_plan(self, signal, open_positions_dict):
        """
        Valida la señal contra la lógica de Cupos Dinámicos y Estrategia.
        """
        strategy = signal.get('strategy')
        side = signal.get('signal') # LONG/SHORT
        price = float(signal.get('price'))
        timestamp = signal.get('timestamp')
        
        # 1. Candado Temporal (Evita disparar 2 veces la misma señal exacta)
        memory_key = f"{strategy}_{side}_{timestamp}"
        if memory_key in self.memory: return None

        # 2. VALIDACIÓN INTELIGENTE
        if not self._validar_reglas_inteligentes(signal, open_positions_dict):
            return None

        # 3. VALIDACIÓN ESPECÍFICA SHADOW
        if strategy == 'SHADOW':
            if not self._validar_grid_spacing(signal, open_positions_dict):
                return None

        # === APROBADO ===
        self.memory[memory_key] = True 
        if len(self.memory) > 100: self.memory.clear()

        # Construcción del Plan Base
        plan = {
            'symbol': self.cfg.SYMBOL,
            'strategy': strategy,
            'side': side,
            'mode': signal.get('mode'),
            'entry_price': price,
            'timestamp': timestamp,
            'sl_ref': signal.get('sl_ref') # Dato vital para SMC
        }

        # Configuración según estrategia (ROUTING)
        if strategy == 'GAMMA':
            return self._configurar_gamma_v4_6(plan)
        elif strategy == 'SWING':
            return self._configurar_swing(plan)
        elif strategy == 'SHADOW':
            return self._configurar_shadow(plan, signal.get('atr', 0))
        elif strategy == 'SMC_SNIPER': # <--- RUTA SMC ACTIVADA
            return self._configurar_smc(plan)
            
        return None

    def _validar_reglas_inteligentes(self, signal, open_positions):
        side = signal['signal']
        strategy = signal.get('strategy')
        symbol = self.cfg.SYMBOL
        
        # SMC usa validación de cupos simple (Legacy) por ahora
        if strategy != 'GAMMA':
            return self._validar_cupos_legacy(strategy, open_positions)

        # --- LÓGICA GAMMA (INTACTA) ---
        key = f"{symbol}_{side}"
        existing_pos = open_positions.get(key)
        
        total_slots_used = len(open_positions)
        if total_slots_used >= self.cfg.MAX_RISK_SLOTS:
            self._log(f"⛔ Rechazado: Cupos Globales Llenos ({total_slots_used}/3).")
            return False

        if not existing_pos:
            if total_slots_used == 2:
                lados_ocupados = [p['side'] for p in open_positions.values()]
                if side in lados_ocupados:
                    self._log(f"⛔ Rechazado: 3er Cupo reservado para Cobertura.")
                    return False
                else:
                    self._log(f"🛡️ Aprobado: Activando Cobertura (Cupo 3).")
                    return True
            return True 

        balance = self.fin.get_balance_total()
        cfg = self.cfg.GammaConfig
        std_unit_usd = (balance * cfg.PCT_CAPITAL_PER_TRADE) * self.cfg.LEVERAGE
        
        current_qty = float(existing_pos['qty'])
        current_entry = float(existing_pos['entry_price'])
        current_notional = current_qty * current_entry
        risk_units = current_notional / std_unit_usd if std_unit_usd > 0 else 99
        
        if risk_units > 1.6:
            self._log(f"⛔ Rechazado: Posición {side} ya tiene 2 Cargas.")
            return False
            
        current_price = signal['price']
        if side == 'LONG': pnl_pct = (current_price - current_entry) / current_entry
        else: pnl_pct = (current_entry - current_price) / current_entry
            
        if pnl_pct <= -0.012: return True
        if existing_pos.get('be_triggered', False) or existing_pos.get('tp1_hit', False): return True
            
        self._log(f"⛔ Rechazado: Re-entrada prematura. PnL: {pnl_pct*100:.2f}%")
        return False

    def _validar_cupos_legacy(self, strategy, open_positions):
        count = 0
        for pos in open_positions.values():
            if pos.get('strategy') == strategy: count += 1
                
        if strategy == 'SWING' and count >= self.cfg.MAX_SWING_SLOTS: return False
        if strategy == 'SHADOW' and count >= self.cfg.MAX_SHADOW_SLOTS: return False
        if len(open_positions) >= self.cfg.MAX_RISK_SLOTS: return False
        return True

    def _validar_grid_spacing(self, signal, open_positions):
        cfg = self.cfg.ShadowConfig
        atr = signal.get('atr', 0)
        price = signal.get('price')
        side = signal.get('signal')
        if atr == 0: return True 
        found = False
        last_price = 0
        for pos in open_positions.values():
            if pos.get('strategy') == 'SHADOW' and pos.get('side') == side:
                entry = float(pos.get('entry_price', 0))
                last_price = entry
                found = True
        if found:
            dist = abs(price - last_price)
            min_dist = atr * cfg.MIN_SPACING_ATR
            if dist < min_dist: return False 
        return True

    # --- CONFIGURADORES ---

    def _configurar_smc(self, plan):
        """
        CONFIGURACIÓN SMC PARAMETRIZADA:
        Usa Config.SMCConfig para calcular SL y TPs.
        """
        cfg = self.cfg.SMCConfig # Carga parámetros desde Config
        plan['execution_type'] = 'LIMIT'
        
        # 1. Definir SL con Buffer Configurable
        buffer_pct = cfg.SL_BUFFER_PCT
        entry = plan['entry_price']
        sl_ref = plan.get('sl_ref', entry)
        
        if plan['side'] == 'LONG':
            sl_price = sl_ref * (1 - buffer_pct)
            # Sanity Check
            if sl_price >= entry: sl_price = entry * 0.99
        else:
            sl_price = sl_ref * (1 + buffer_pct)
            if sl_price <= entry: sl_price = entry * 1.01
            
        plan['sl_price'] = sl_price
        
        # 2. Calcular Tamaño (Risk Management)
        risk_usd = cfg.RISK_USD_PER_TRADE
        dist_price = abs(entry - sl_price)
        
        if dist_price == 0: return None
        
        # Fórmula: Cantidad = Riesgo_USD / Distancia_SL
        plan['qty'] = risk_usd / dist_price
        
        # 3. Definir Take Profits (Ratios R:R Configurables)
        risk_dist = dist_price
        
        if plan['side'] == 'LONG':
            tp1 = entry + (risk_dist * cfg.RR_TP1)
            tp2 = entry + (risk_dist * cfg.RR_TP2)
        else:
            tp1 = entry - (risk_dist * cfg.RR_TP1)
            tp2 = entry - (risk_dist * cfg.RR_TP2)
            
        plan['tp_map'] = [
            {'id': 'TP1', 'price_target': tp1, 'qty_pct': cfg.TP1_QTY_PCT}, 
            {'id': 'TP2', 'price_target': tp2, 'qty_pct': (1 - cfg.TP1_QTY_PCT)} 
        ]
        
        return plan

    def _configurar_gamma_v4_6(self, plan):
        cfg = self.cfg.GammaConfig
        plan['execution_type'] = 'MARKET'
        balance = self.fin.get_balance_total()
        if balance <= 0: balance = 1000 
        invested_usd = balance * cfg.PCT_CAPITAL_PER_TRADE * self.cfg.LEVERAGE
        if plan['entry_price'] > 0: plan['qty'] = invested_usd / plan['entry_price']
        else: plan['qty'] = 0
        mode = plan.get('mode', 'GAMMA_NORMAL')
        sl_pct = cfg.SL_NORMAL if 'NORMAL' in mode else cfg.SL_HEDGE
        entry = plan['entry_price']
        if plan['side'] == 'LONG':
            plan['sl_price'] = entry * (1 - sl_pct)
            tp1 = entry * (1 + cfg.TP_1_DIST)
            tp2 = entry * (1 + cfg.TP_2_DIST)
        else:
            plan['sl_price'] = entry * (1 + sl_pct)
            tp1 = entry * (1 - cfg.TP_1_DIST)
            tp2 = entry * (1 - cfg.TP_2_DIST)
        plan['tp_map'] = [
            {'id': 'TP1', 'price_target': tp1, 'qty_pct': cfg.TP_1_QTY},
            {'id': 'TP2', 'price_target': tp2, 'qty_pct': cfg.TP_2_QTY}
        ]
        return plan

    def _configurar_swing(self, plan):
        cfg = self.cfg.SwingConfig
        plan['execution_type'] = 'LIMIT'
        plan['qty'] = self._calcular_qty(cfg.RISK_USD_PER_TRADE, plan['entry_price'])
        entry = plan['entry_price']
        if plan['side'] == 'LONG': plan['sl_price'] = entry * (1 - cfg.SL_INIT_NORMAL)
        else: plan['sl_price'] = entry * (1 + cfg.SL_INIT_NORMAL)
        return plan

    def _configurar_shadow(self, plan, atr):
        cfg = self.cfg.ShadowConfig
        plan['execution_type'] = 'LIMIT'
        plan['qty'] = self._calcular_qty(cfg.BASE_UNIT_USD, plan['entry_price'])
        sl_dist = atr * 10 if atr > 0 else plan['entry_price'] * 0.10
        entry = plan['entry_price']
        if plan['side'] == 'LONG': plan['sl_price'] = entry - sl_dist
        else: plan['sl_price'] = entry + sl_dist
        return plan

    def _calcular_qty(self, usd_amount, price):
        return 0 if price == 0 else usd_amount / price