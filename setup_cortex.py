# =============================================================================
# UBICACIÓN: setup_cortex.py
# DESCRIPCIÓN: INSTALADOR DE INFRAESTRUCTURA CORTEX (LABORATORIO IA)
# =============================================================================
import os

def crear_estructura():
    base_path = "laboratory"
    sub_folders = ["data", "reports", "reports/optimization_requests"]
    
    # 1. Crear Carpeta Principal
    if not os.path.exists(base_path):
        os.makedirs(base_path)
        print(f"✅ Carpeta '{base_path}' creada.")
    else:
        print(f"ℹ️ Carpeta '{base_path}' ya existe.")

    # 2. Crear Sub-carpetas
    for sub in sub_folders:
        path = os.path.join(base_path, sub)
        if not os.path.exists(path):
            os.makedirs(path)
            print(f"✅ Sub-carpeta '{path}' creada.")

    # 3. Crear __init__.py para tratarlo como paquete
    init_file = os.path.join(base_path, "__init__.py")
    if not os.path.exists(init_file):
        with open(init_file, "w") as f: f.write("")
        print(f"✅ Archivo '{init_file}' creado.")

if __name__ == "__main__":
    print("🛠️ INICIANDO CONSTRUCCIÓN DEL LABORATORIO CORTEX...")
    crear_estructura()
    print("✨ INSTALACIÓN COMPLETA. Ahora puedes guardar los módulos en 'laboratory/'.")