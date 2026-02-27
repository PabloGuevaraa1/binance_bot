import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.animation as animation
from matplotlib.gridspec import GridSpec
import os

# ==========================================
# 1. CONFIGURACIÓN DEL SISTEMA (Rutas Corregidas)
# ==========================================
class Config:
    # BASE_DIR es donde está ESTE archivo (la carpeta 'tests')
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    
    # Navegamos: Desde 'tests', subimos un nivel ('..') y entramos a 'data'
    # os.path.normpath limpia la ruta para que se vea bien en Windows
    DATA_DIR = os.path.normpath(os.path.join(BASE_DIR, '..', 'data', 'historical'))
    
    ASSET_NAME = "AAVEUSDT"
    TIMEFRAME = "1m"
    FILE_NAME = f"{ASSET_NAME}_{TIMEFRAME}.csv"
    FULL_PATH = os.path.join(DATA_DIR, FILE_NAME)

    # Configuración Visual
    VENTANA_VELAS = 150    # Zoom
    VELOCIDAD_MS = 50      # Velocidad
    SKIP_CANDLES = 1       # Saltos de velas por frame

# ==========================================
# 2. MOTOR DE CÁLCULO (INDICADORES)
# ==========================================
class Indicadores:
    @staticmethod
    def calcular_todo(df):
        df = df.copy()
        df.columns = [c.lower().strip() for c in df.columns]
        
        # 1. RSI (14)
        delta = df['close'].diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        rs = gain / loss
        df['rsi'] = 100 - (100 / (1 + rs))
        
        # 2. Bandas de Bollinger (20, 2)
        df['bb_mid'] = df['close'].rolling(window=20).mean()
        df['bb_std'] = df['close'].rolling(window=20).std()
        df['bb_upper'] = df['bb_mid'] + (df['bb_std'] * 2)
        df['bb_lower'] = df['bb_mid'] - (df['bb_std'] * 2)
        
        # 3. MACD (12, 26, 9)
        ema12 = df['close'].ewm(span=12, adjust=False).mean()
        ema26 = df['close'].ewm(span=26, adjust=False).mean()
        df['macd'] = ema12 - ema26
        df['macd_signal'] = df['macd'].ewm(span=9, adjust=False).mean()
        df['macd_hist'] = df['macd'] - df['macd_signal']
        
        # 4. Volumen Promedio (para colorear)
        df['vol_ma'] = df['volume'].rolling(window=20).mean()
        
        return df.dropna().reset_index(drop=True)

# ==========================================
# 3. MOTOR GRÁFICO (VISUALIZADOR)
# ==========================================
class SimuladorGrafico:
    def __init__(self, df):
        self.df = df
        self.idx = Config.VENTANA_VELAS
        self.paused = False

        plt.style.use('dark_background')
        self.fig = plt.figure(figsize=(16, 9))
        self.fig.suptitle(f"SENTINEL VISUAL | {Config.ASSET_NAME} ({Config.TIMEFRAME})", fontsize=14, color='gold')
        
        # Layout mejorado: Precio, RSI, MACD
        self.gs = GridSpec(4, 1, height_ratios=[3, 1, 1, 0.5], hspace=0.08)

        self.ax_main = self.fig.add_subplot(self.gs[0])
        self.ax_rsi = self.fig.add_subplot(self.gs[1], sharex=self.ax_main)
        self.ax_macd = self.fig.add_subplot(self.gs[2], sharex=self.ax_main)
        self.ax_vol = self.fig.add_subplot(self.gs[3], sharex=self.ax_main)

        self.fig.canvas.mpl_connect('key_press_event', self.on_key)
        
        self.anim = animation.FuncAnimation(
            self.fig, self.update, interval=Config.VELOCIDAD_MS, 
            save_count=200, cache_frame_data=False
        )

    def on_key(self, event):
        if event.key == ' ':
            self.paused = not self.paused
            if self.paused: self.anim.event_source.stop()
            else: self.anim.event_source.start()
        elif event.key == 'right':
            self.idx += 1
            self.update(0)
            self.fig.canvas.draw()

    def update(self, frame):
        if self.paused: return
        if self.idx >= len(self.df) - 1:
            print("--- FIN DE DATOS ---")
            self.anim.event_source.stop()
            return

        start = max(0, self.idx - Config.VENTANA_VELAS)
        end = self.idx
        data = self.df.iloc[start:end]
        
        self.ax_main.clear()
        self.ax_rsi.clear()
        self.ax_macd.clear()
        self.ax_vol.clear()
        
        indices = np.arange(len(data))
        
        # --- PRECIO ---
        up = data[data.close >= data.open]
        down = data[data.close < data.open]
        
        idx_up = [i for i, x in enumerate(data.index) if x in up.index]
        idx_down = [i for i, x in enumerate(data.index) if x in down.index]
        
        self.ax_main.vlines(indices, data.low, data.high, color='#666666', linewidth=0.8)
        self.ax_main.bar(idx_up, up.close - up.open, bottom=up.open, color='#00ff00', width=0.6)
        self.ax_main.bar(idx_down, down.close - down.open, bottom=down.open, color='#ff0000', width=0.6)
        
        # Bandas Bollinger
        self.ax_main.plot(indices, data['bb_upper'], color='cyan', alpha=0.3, linewidth=0.8)
        self.ax_main.plot(indices, data['bb_lower'], color='cyan', alpha=0.3, linewidth=0.8)
        self.ax_main.fill_between(indices, data['bb_upper'], data['bb_lower'], color='cyan', alpha=0.05)
        
        # Etiqueta
        last_val = data.iloc[-1]
        self.ax_main.text(indices[-1], last_val.close, f" {last_val.close:.2f}", color='white', fontsize=9)
        self.ax_main.set_ylabel('Precio')
        self.ax_main.grid(True, alpha=0.1)

        # --- RSI ---
        self.ax_rsi.plot(indices, data['rsi'], color='yellow', linewidth=1)
        self.ax_rsi.axhline(70, color='red', linestyle='--', alpha=0.4)
        self.ax_rsi.axhline(30, color='green', linestyle='--', alpha=0.4)
        self.ax_rsi.set_ylim(0, 100)
        self.ax_rsi.set_ylabel('RSI')
        self.ax_rsi.set_yticks([30, 70])
        
        # --- MACD ---
        self.ax_macd.plot(indices, data['macd'], color='white', linewidth=0.8)
        self.ax_macd.plot(indices, data['macd_signal'], color='orange', linewidth=0.8)
        cols_macd = ['#00ff00' if v >= 0 else '#ff0000' for v in data['macd_hist']]
        self.ax_macd.bar(indices, data['macd_hist'], color=cols_macd, alpha=0.6)
        self.ax_macd.set_ylabel('MACD')
        
        # --- VOLUMEN ---
        self.ax_vol.bar(idx_up, up['volume'], color='#00ff00', alpha=0.5)
        self.ax_vol.bar(idx_down, down['volume'], color='#ff0000', alpha=0.5)
        self.ax_vol.set_ylabel('Vol')

        # Eje X Tiempo (Solo abajo)
        ticks_idx = np.linspace(0, len(data)-1, 6, dtype=int)
        ticks_lbl = [data.iloc[i]['time'].strftime('%H:%M') for i in ticks_idx]
        self.ax_vol.set_xticks(ticks_idx)
        self.ax_vol.set_xticklabels(ticks_lbl)
        
        # Ocultar ticks intermedios
        plt.setp(self.ax_main.get_xticklabels(), visible=False)
        plt.setp(self.ax_rsi.get_xticklabels(), visible=False)
        plt.setp(self.ax_macd.get_xticklabels(), visible=False)

        self.idx += Config.SKIP_CANDLES

# ==========================================
# 4. EJECUCIÓN
# ==========================================
if __name__ == "__main__":
    print(f"🔎 Buscando archivo en: {Config.FULL_PATH}")
    
    if os.path.exists(Config.FULL_PATH):
        print("✅ Archivo encontrado. Cargando Simulador...")
        try:
            raw_df = pd.read_csv(Config.FULL_PATH)
            
            # Auto-detectar columna de tiempo
            col_time = 'time' if 'time' in raw_df.columns else 'timestamp'
            if 'timestamp' in raw_df.columns and not 'time' in raw_df.columns:
                raw_df['time'] = pd.to_datetime(raw_df['timestamp'], unit='ms')
            else:
                raw_df['time'] = pd.to_datetime(raw_df[col_time])
                
            df_proc = Indicadores.calcular_todo(raw_df)
            print("🚀 Iniciando Ventana Gráfica...")
            print("[ESPACIO] = Pausa | [FLECHA DER] = Avanzar paso a paso")
            
            sim = SimuladorGrafico(df_proc)
            plt.show()
            
        except Exception as e:
            print(f"❌ Error leyendo el CSV: {e}")
    else:
        print("\n❌ ERROR CRÍTICO: Archivo no encontrado.")
        print(f"Ruta intentada: {Config.FULL_PATH}")
        print("Verifica que la carpeta 'data/historical' exista en 'Sentinel_Pro'.")