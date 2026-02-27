# =============================================================================
# UBICACIÓN: laboratory/lab_assistant.py
# DESCRIPCIÓN: ASISTENTE CORTEX V1.0 (INTERFAZ HUMANO-IA)
# =============================================================================

import pandas as pd
import os
import glob
import sys

# Añadir root para imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config.config import Config

class LabAssistant:
    def __init__(self):
        self.report_dir = os.path.join("laboratory", "reports")
        
    def obtener_ultimo_reporte(self):
        """Busca el archivo CSV más reciente generado por el Minero."""
        list_of_files = glob.glob(os.path.join(self.report_dir, 'RADIOGRAFIA_MERCADO_*.csv'))
        if not list_of_files:
            return None
        return max(list_of_files, key=os.path.getctime)

    def analizar_patrones(self, df):
        """
        Analiza estadísticas básicas de los eventos capturados.
        Busca qué indicadores tienen mayor correlación con la magnitud del movimiento.
        """
        if df.empty: return "Sin datos para analizar."
        
        # Filtramos solo columnas numéricas de indicadores
        cols_indicadores = [c for c in df.columns if ('rsi' in c or 'adx' in c or 'volumen' in c or 'delta' in c)]
        if not cols_indicadores: return "No se encontraron columnas de indicadores válidas."

        resumen = []
        resumen.append(f"📊 **ANÁLISIS DE LA RED (Muestra: {len(df)} eventos)**")
        
        # 1. Separar por dirección (Alcista vs Bajista)
        for tipo in ['ALCISTA', 'BAJISTA']:
            df_tipo = df[df['tipo_movimiento'] == tipo]
            if df_tipo.empty: continue
            
            resumen.append(f"\n🔹 **MOVIMIENTOS {tipo} ({len(df_tipo)})**")
            
            # 2. Promedios clave
            avg_magnitud = df_tipo['magnitud_pct'].mean()
            resumen.append(f"   - Magnitud Promedio del movimiento: {avg_magnitud:.2f}%")
            
            # 3. Detectar "Huellas" (Indicadores extremos o consistentes)
            for col in cols_indicadores:
                val_promedio = df_tipo[col].mean()
                val_std = df_tipo[col].std()
                
                # Si la desviación estándar es baja, el patrón es fuerte (todos se parecen)
                # O si el valor es extremo (ej. RSI muy bajo o alto)
                es_patron = False
                nota = ""
                
                if 'rsi' in col:
                    if val_promedio < 35: 
                        es_patron = True; nota = "SOBREVENTA"
                    elif val_promedio > 65: 
                        es_patron = True; nota = "SOBRECOMPRA"
                
                if 'adx' in col and val_promedio > 30:
                    es_patron = True; nota = "TENDENCIA FUERTE"
                    
                if es_patron:
                    resumen.append(f"   - 🎯 Pista en {col}: Promedio {val_promedio:.1f} ({nota})")

        return "\n".join(resumen)

    def generar_prompt_tecnico(self):
        """
        Construye el mensaje final para enviar a Telegram/IA.
        """
        archivo = self.obtener_ultimo_reporte()
        if not archivo:
            return "⚠️ CORTEX: No hay radiografías recientes. Ejecuta el Minero primero."
            
        try:
            df = pd.read_csv(archivo)
            analisis = self.analizar_patrones(df)
            
            prompt = (
                "🤖 **REPORTE DE INTELIGENCIA CORTEX**\n"
                "-------------------------------------\n"
                f"{analisis}\n"
                "-------------------------------------\n"
                "🧠 **SOLICITUD DE OPTIMIZACIÓN IA:**\n"
                "He detectado estos patrones en los movimientos recientes de AAVEUSDT.\n"
                "Basado en estos datos promedios, ¿qué ajuste sugieres para los umbrales\n"
                "de entrada de la estrategia Gamma/SMC?\n"
                "(Copia este mensaje y pásalo a tu IA de análisis)."
            )
            return prompt
            
        except Exception as e:
            return f"❌ Error analizando reporte: {str(e)}"

if __name__ == "__main__":
    # Prueba manual
    assistant = LabAssistant()
    print(assistant.generar_prompt_tecnico())