# =============================================================================
# UBICACIÓN: laboratory/optimizer_engine.py
# DESCRIPCIÓN: MOTOR DE EVOLUCIÓN AUTÓNOMA (CORTEX AUTO-ML V1.0)
# =============================================================================

import pandas as pd
import json
import os
import itertools
import glob
from datetime import datetime

class OptimizerEngine:
    def __init__(self):
        # Rutas relativas seguras
        self.base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.reports_dir = os.path.join(self.base_dir, "laboratory", "reports")
        self.dna_template = os.path.join(self.base_dir, "config", "strategy_dna.json")
        self.output_file = os.path.join(self.reports_dir, "optimization_ranking.json")
        
        # ESPACIO DE BÚSQUEDA (GRID SEARCH)
        # El bot probará todas estas combinaciones
        self.grid_search_params = {
            'peso_rsi': [0.1, 0.3, 0.5, 0.7],
            'peso_adx': [0.1, 0.3, 0.5],
            'peso_volumen': [0.2, 0.4, 0.6, 0.8],
            'peso_tendencia_macro': [0.1, 0.3, 0.5],
            'umbral_disparo': [65, 70, 75, 80]
        }

    def cargar_radiografia_mas_reciente(self):
        """Busca el último CSV generado por el PatternMiner."""
        patron = os.path.join(self.reports_dir, 'RADIOGRAFIA_MERCADO_*.csv')
        list_of_files = glob.glob(patron)
        if not list_of_files:
            return None
        # Retorna el más nuevo
        return max(list_of_files, key=os.path.getctime)

    def fitness_function(self, row, dna):
        """
        Simula si el bot habría disparado con este ADN específico.
        Retorna: Puntos de Certeza (0-100)
        """
        score = 0
        total_pesos = dna['peso_rsi'] + dna['peso_adx'] + dna['peso_volumen'] + dna['peso_tendencia_macro']
        if total_pesos == 0: return 0 # Evitar div/0
        
        # 1. Evaluación RSI (Buscamos extremos para SMC)
        # Asumimos que la radiografía trae columnas como '5m_rsi', '15m_rsi'
        # Usaremos 15m como proxy general para esta prueba
        rsi = row.get('15m_rsi', 50)
        if rsi < 30 or rsi > 70: 
            score += (100 * dna['peso_rsi'])
        elif rsi < 40 or rsi > 60:
            score += (50 * dna['peso_rsi'])
            
        # 2. Evaluación ADX (Fuerza)
        adx = row.get('1h_adx', 0)
        if adx > 25: 
            score += (100 * dna['peso_adx'])
            
        # 3. Evaluación Volumen (Confirmación)
        # El miner guarda 'vol_change' como string UP/DN/EQ? 
        # Si no, usamos el valor crudo. Asumamos que buscamos confluencia.
        # Simplificación: Si el volumen subió (delta positivo), suma.
        # Nota: Ajustar según lo que realmente guarde el Miner.
        if row.get('15m_volumen', 0) > 0: # Placeholder lógico
             score += (50 * dna['peso_volumen'])

        # 4. Evaluación Tendencia (Alineación)
        # Si la tendencia 4H coincide con el movimiento real detectado
        trend_4h = row.get('4h_trend_200', 'NEUTRAL')
        movimiento_real = row.get('tipo_movimiento', 'NEUTRAL') # ALCISTA/BAJISTA
        
        mapping = {'ALCISTA': 'BULL', 'BAJISTA': 'BEAR'}
        if mapping.get(movimiento_real) == trend_4h:
             score += (100 * dna['peso_tendencia_macro'])

        # Normalizar score final
        final_score = (score / total_pesos) if total_pesos > 0 else 0
        
        # Decisión Binaria: ¿Dispara?
        disparo = 1 if final_score >= dna['umbral_disparo'] else 0
        return disparo

    def ejecutar_simulacion(self):
        """
        Ejecuta el ciclo de optimización masiva.
        """
        archivo_csv = self.cargar_radiografia_mas_reciente()
        if not archivo_csv:
            print("❌ CORTEX: No hay datos de radiografía. Ejecuta primero 'pattern_miner.py'.")
            return

        print(f"📂 Cargando datos de entrenamiento: {os.path.basename(archivo_csv)}")
        df = pd.read_csv(archivo_csv)
        if df.empty:
            print("⚠️ El archivo de datos está vacío.")
            return

        print("🧪 Generando combinaciones genéticas...")
        keys, values = zip(*self.grid_search_params.items())
        combinaciones = [dict(zip(keys, v)) for v in itertools.product(*values)]
        print(f"⚡ Iniciando prueba de estrés con {len(combinaciones)} estrategias...")

        resultados_ranking = []

        # --- BUCLE DE FUERZA BRUTA INTELIGENTE ---
        for i, dna in enumerate(combinaciones):
            # Probar este ADN contra TODA la historia capturada
            # El objetivo es maximizar la detección de estos eventos (Recall)
            aciertos = df.apply(lambda row: self.fitness_function(row, dna), axis=1).sum()
            fidelidad_pct = (aciertos / len(df)) * 100
            
            # Solo guardamos si tiene un mínimo de decencia (>50%)
            if fidelidad_pct > 50:
                resultados_ranking.append({
                    "dna": dna,
                    "fidelidad": round(fidelidad_pct, 2),
                    "aciertos": int(aciertos),
                    "total_muestras": len(df)
                })
            
            # Log de progreso simple cada 500 iteraciones
            if i % 500 == 0: print(f"   ... Procesando genoma #{i}")

        # --- SELECCIÓN NATURAL (TOP 3) ---
        print("🏆 Calculando el Podio de Honor...")
        resultados_ranking.sort(key=lambda x: x['fidelidad'], reverse=True)
        top_3 = resultados_ranking[:3]

        self.guardar_resultados(top_3)

    def guardar_resultados(self, top_candidates):
        """Guarda el Top 3 en un archivo JSON separado."""
        reporte = {
            "fecha_optimizacion": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "total_estrategias_probadas": len(self.grid_search_params['peso_rsi']) * len(self.grid_search_params['peso_adx']) * len(self.grid_search_params['peso_volumen']) * len(self.grid_search_params['peso_tendencia_macro']) * len(self.grid_search_params['umbral_disparo']),
            "top_3_candidatos": top_candidates
        }
        
        with open(self.output_file, 'w') as f:
            json.dump(reporte, f, indent=4)
            
        print(f"\n✅ OPTIMIZACIÓN COMPLETADA.")
        print(f"📄 Reporte guardado en: {self.output_file}")
        print("🥇 MEJOR CANDIDATO:")
        if top_candidates:
            best = top_candidates[0]
            print(f"   Fidelidad: {best['fidelidad']}%")
            print(f"   ADN: {best['dna']}")
        else:
            print("   (Ninguna estrategia superó el umbral mínimo de 50%)")

if __name__ == "__main__":
    engine = OptimizerEngine()
    engine.ejecutar_simulacion()