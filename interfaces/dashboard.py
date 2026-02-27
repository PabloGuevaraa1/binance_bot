# =============================================================================
# UBICACIÓN: interfaces/dashboard.py
# DESCRIPCIÓN: CENTRO DE COMANDO TÁCTICO V19.5 (RSI DIR + MACD DIR)
# =============================================================================

import os
import time
from datetime import datetime
from config.config import Config
from data.calculator import Calculator

# LIBRERÍA RICH (Manejo robusto de importaciones)
RICH_AVAILABLE = False
try:
    # Intentamos la importación moderna (Rich 10+)
    from rich.console import Console, Group
    from rich.table import Table
    from rich import box
    from rich.panel import Panel
    from rich.text import Text
    from rich.align import Align
    from rich.layout import Layout
    RICH_AVAILABLE = True
except ImportError as e:
    print(f"⚠️ [DASHBOARD] Error cargando Rich: {e}")
    print("ℹ️ Intentando fallback...")
    try:
        # Intento Legacy (Rich < 10)
        from rich.console import Console
        from rich.group import Group
        from rich.table import Table
        from rich import box
        from rich.panel import Panel
        from rich.text import Text
        from rich.align import Align
        RICH_AVAILABLE = True
    except ImportError:
        print("❌ [DASHBOARD] Fallo crítico cargando librería visual. Usando modo texto.")
        RICH_AVAILABLE = False

class Dashboard:
    def __init__(self):
        self.start_time = time.time()
        if RICH_AVAILABLE:
            self.console = Console()
        else:
            self.console = None

    def render(self, data):
        """
        Renderiza la interfaz completa.
        ESTRATEGIA ANTI-FLICKER: Calcular todo ANTES de limpiar la pantalla.
        """
        # Fallback
        if not RICH_AVAILABLE:
            self._render_legacy(data)
            return

        # =====================================================================
        # 1. FASE DE CÁLCULO (MANTENIENDO PANTALLA ANTERIOR)
        # =====================================================================
        
        try:
            # A. Datos Generales
            price = data.get('price', 0.0)
            fin = data.get('financials', {})
            conn = data.get('connections', {})
            positions = data.get('positions', [])
            
            uptime = str(datetime.now() - datetime.fromtimestamp(self.start_time)).split('.')[0]
            balance = fin.get('balance', 0.0)
            
            # B. Matriz Matemática (Lectura de disco pesada)
            matriz_data = Calculator.generar_matriz_dashboard(Config.SYMBOL, Config.DIR_DATA)

            # =====================================================================
            # 2. FASE DE CONSTRUCCIÓN VISUAL (EN MEMORIA)
            # =====================================================================

            # --- HEADER COMPACTO Y UNIFICADO ---
            status_api = "🟢" if conn.get('binance') else "🔴"
            
            header_content = (
                f"🤖 {Config.BOT_NAME} | ⏱️ {uptime} | "
                f"💰 BAL: ${balance:,.0f} | 📡 API: {status_api} | "
                f"💎 {Config.SYMBOL}: ${price:,.2f}"
            )
            
            header_text = Text(header_content, style="bold white on blue")
            panel_header = Panel(Align.center(header_text), box=box.SQUARE, style="blue")

            # --- TABLA MATRIZ (ORIENTACIÓN CLÁSICA: FILAS = TFs) ---
            table_matrix = Table(box=box.SQUARE, show_lines=True, header_style="bold cyan")
            
            # Definición de Columnas (MERGED)
            table_matrix.add_column("TF", justify="center", style="bold white", width=6)
            table_matrix.add_column("TEND", justify="center", width=6)
            table_matrix.add_column("RSI (Ant|Act)", justify="center", width=20) 
            table_matrix.add_column("ADX (14)", justify="center", width=10)
            
            # AUMENTO DE ANCHO A 14 PARA MACD + ICONO
            table_matrix.add_column("MACD", justify="center", width=14)
            
            table_matrix.add_column("VOLUMEN", justify="center", width=12)      
            table_matrix.add_column("BB W%", justify="center", width=10)
            table_matrix.add_column("STOCH K", justify="center", width=10)
            table_matrix.add_column("DIV", justify="center", width=8)           

            # Construcción de Filas
            tfs_order = ['1m', '3m', '5m', '15m', '30m', '1h', '4h', '1d']
            
            for tf in tfs_order:
                ind = matriz_data.get(tf, {})
                if not ind:
                    table_matrix.add_row(tf, "-", "-", "-", "-", "-", "-", "-", "-")
                    continue
                
                # Trend
                trend_val = ind.get('trend', 0)
                trend_str = self._fmt_trend(trend_val)
                
                # RSI (Dual Logic + Direction)
                rsi_val = ind.get('rsi', 50)
                rsi_prev = ind.get('rsi_prev', rsi_val) 
                
                rsi_dir_icon = "🟡 ─" 
                if rsi_val > rsi_prev: rsi_dir_icon = "🟢 ▲"
                elif rsi_val < rsi_prev: rsi_dir_icon = "🔴 ▼"
                
                c_rsi = self._col_rsi(rsi_val)
                rsi_str = f"[{c_rsi}]{self._fmt_decimal(rsi_prev)} | {self._fmt_decimal(rsi_val)}[/] {rsi_dir_icon}"
                
                # ADX
                adx_val = ind.get('adx', 0)
                adx_str = f"[{self._col_adx(adx_val)}]{self._fmt_decimal(adx_val)}[/]"
                
                # MACD (Logic + Direction)
                macd_val = ind.get('macd_hist', 0)
                # Intentamos obtener el previo, si no existe usamos el actual (dará amarillo)
                macd_prev = ind.get('macd_hist_prev', macd_val) 
                
                macd_dir_icon = "🟡 ─"
                if macd_val > macd_prev: macd_dir_icon = "🟢 ▲"
                elif macd_val < macd_prev: macd_dir_icon = "🔴 ▼"
                
                macd_str = f"[{self._col_macd(macd_val)}]{self._fmt_decimal_2(macd_val)}[/] {macd_dir_icon}"
                
                # Vol (Enriched Logic)
                vol_txt = ind.get('vol_change', '-')
                vol_val = ind.get('vol_val', 0)
                vol_num_str = self._format_vol(vol_val)
                c_vol = self._col_vol(vol_txt)
                vol_str = f"[{c_vol}]{vol_txt} {vol_num_str}[/]"
                
                # BB
                bb_val = ind.get('bb_width', 0)
                bb_str = self._fmt_percent(bb_val)
                
                # Stoch
                stoch_val = ind.get('stoch_k', 50)
                stoch_str = f"[{self._col_stoch(stoch_val)}]{self._fmt_decimal(stoch_val)}[/]"
                
                # DIV (Conservado)
                div_val = ind.get('div', 0)
                div_str = f"[{self._col_div(div_val)}]{self._fmt_div(div_val)}[/]"

                table_matrix.add_row(
                    tf, trend_str, rsi_str, adx_str, macd_str, vol_str, bb_str, stoch_str, div_str
                )

            # --- TABLA POSICIONES (CONSERVADA) ---
            table_pos = Table(box=box.SQUARE, show_lines=True, header_style="bold magenta")
            table_pos.add_column("ID", width=8)
            table_pos.add_column("SIDE", width=6)
            table_pos.add_column("MODO", width=14)
            table_pos.add_column("ENTRY", justify="right", width=10)
            table_pos.add_column("QTY", justify="right", width=8)
            table_pos.add_column("PNL %", justify="right", width=10)
            table_pos.add_column("ESTADO", width=15)
            table_pos.add_column("SL / TP", width=20)

            MIN_ROWS = 2
            rendered_rows = 0
            
            if positions:
                for p in positions:
                    self._add_position_row(table_pos, p)
                    rendered_rows += 1
            
            while rendered_rows < MIN_ROWS:
                table_pos.add_row(" ", " ", " ", " ", " ", " ", " ", " ")
                rendered_rows += 1

            # --- FOOTER ---
            footer = Panel("📟 SISTEMA OPERATIVO Y VIGILANTE. ESCANEO CONTINUO...", style="dim white", box=box.SIMPLE)

            vista_completa = Group(panel_header, table_matrix, table_pos, footer)
            
            os.system('cls' if os.name == 'nt' else 'clear')
            self.console.print(vista_completa)
            
        except Exception as e:
            print(f"⚠️ Error Renderizado Dashboard: {e}")

    # =========================================================================
    # HELPERS DE FORMATO Y COLOR
    # =========================================================================
    
    def _add_position_row(self, table, p):
        entry = float(p.get('entry_price', 0))
        qty = float(p.get('qty', 0))
        sl = float(p.get('sl_price', 0))
        side = p.get('side', 'UNK')
        pnl_pct = p.get('pnl_pct', 0) * 100
        
        is_blindada = False
        if side == 'LONG' and sl > entry: is_blindada = True
        if side == 'SHORT' and sl < entry: is_blindada = True
        
        status_txt = "🔒 BLINDADA" if is_blindada else "🛡️ PROTEGIDA"
        status_style = "bold green" if is_blindada else "yellow"
        pnl_style = "green" if pnl_pct > 0 else "red"
        side_style = "blue" if side == 'LONG' else "magenta"
        oid = str(p.get('id', 'unk'))[:8]

        table.add_row(
            oid,
            f"[{side_style}]{side}[/]",
            p.get('mode', 'MANUAL')[:14],
            f"${entry:,.2f}",
            f"{qty:.2f}",
            f"[{pnl_style}]{pnl_pct:+.2f}%[/]",
            f"[{status_style}]{status_txt}[/]",
            f"SL: {sl:.2f}"
        )

    def _fmt_trend(self, val):
        if val == 1: return "🟢 ▲"
        if val == -1: return "🔴 ▼"
        return "🟡 ─"

    def _format_vol(self, num): 
        """Convierte números grandes a formato leíble (K, M)."""
        try:
            num = float(num)
            if num >= 1_000_000: return f"{num/1_000_000:.1f}M"
            if num >= 1_000: return f"{num/1_000:.1f}K"
            return str(int(num))
        except: return "0"

    def _fmt_decimal(self, val): return f"{val:04.1f}"
    def _fmt_decimal_2(self, val): return f"{val:+.2f}"
    def _fmt_percent(self, val): return f"{val:05.2f}%"
    
    def _fmt_div(self, val):
        if val == 0 or val == '-': return "-"
        return str(val)

    def _col_rsi(self, val): return "green" if val < 30 else ("red" if val > 70 else "yellow")
    def _col_adx(self, val): return "green" if val > 25 else "yellow"
    def _col_macd(self, val): return "green" if val > 0 else "red"
    def _col_stoch(self, val): return "green" if val < 20 else ("red" if val > 80 else "yellow")
    
    def _col_vol(self, val):
        if str(val) == "UP": return "green"
        if str(val) == "DN": return "red"
        return "yellow"
    
    def _col_div(self, val):
        if val == 'BULL': return "bold green"
        if val == 'BEAR': return "bold red"
        return "white"

    def _render_legacy(self, data):
        print(f"--- DASHBOARD LEGACY ---")
        print(f"PRICE: {data.get('price')}")