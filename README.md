# 🚀 SkyDive para Windows

**Tu copiloto de IA de voz y pantalla en tiempo real para Windows** — inspirado en OpenAI Skydive, completamente gratuito y de código abierto.

Ve tu pantalla en vivo, mueve el ratón, escribe texto (con tildes y `ñ` en cualquier idioma), abre aplicaciones, dibuja círculos/flechas sobre tu escritorio para enseñarte a usar programas y te escucha/responde en voz alta en español.

Funciona con **Google Gemini (plan gratis)**, **OpenAI**, **OpenRouter**, **Ollama local (100% offline)** y trae un **Modo Demo** integrado que funciona nada más abrirlo sin necesidad de API Key.

---

## 📦 Descarga e instalación (3 opciones)

### Opción 1: Ejecutable directo `.exe` (Recomendada — sin instalar Python)
1. Ve a la sección de [**Releases**](https://github.com/rubioivan2988-coder/skydive-windows/releases) y descarga **`SkyDive-Windows-x64.exe`**.
2. Haz doble clic en el archivo para iniciar la barra flotante de SkyDive.
   *(Si Windows SmartScreen muestra un aviso porque el ejecutable no está firmado comercialmente, haz clic en **"Más información" → "Ejecutar de todas formas"**).*

### Opción 2: Versión Portable `.zip` (arranque más rápido)
1. Descarga **`SkyDive-Windows-Portable-x64.zip`** desde Releases.
2. Descomprímelo en cualquier carpeta y ejecuta **`SkyDive-Windows-Portable-x64.exe`**.

### Opción 3: Desde código fuente (1 clic)
1. Descarga o clona este repositorio.
2. Haz doble clic en **`iniciar_skydive.bat`** (requiere Python 3.11+ en PATH). Crea el entorno virtual, instala las dependencias y abre SkyDive automáticamente.

---

## ⚡ Cómo activarlo con Google Gemini GRATIS (30 segundos)

1. Abre SkyDive y pulsa el icono de engranaje (**⚙**).
2. Deja seleccionado **Google Gemini (Recomendado — tiene plan gratis)**.
3. Obtén tu clave gratuita en [Google AI Studio (aistudio.google.com/apikey)](https://aistudio.google.com/apikey).
4. Pégala en el campo **API Key**, pulsa **Detectar modelos** para verificar la conexión y haz clic en **Guardar ajustes**.

También puedes usar **OpenAI**, **OpenRouter** o **Ollama local** (`http://127.0.0.1:11434`) para máxima privacidad.

---

## 🎮 Controles y atajos

| Acción | Cómo hacerlo |
| :--- | :--- |
| **Hablar o mostrar la barra** | `Ctrl + Shift + Space` (o botón 🎤) |
| **Parada de emergencia total** | Pulsa **`Esc` dos veces** en menos de 1 segundo (o botón rojo ⏹) |
| **Retomar el control manual** | Simplemente **mueve tu ratón** mientras SkyDive actúa; se pausará al instante |
| **Modo ⚡ Controlar** | Opera tu ratón y teclado en tiempo real |
| **Modo 🎯 Guía** | No hace clics reales: dibuja círculos, flechas y etiquetas para guiarte |
| **Modo 🧪 Simular** | Muestra qué acciones ejecutaría sin tocar el cursor |

### Comandos instantáneos (sin gastar tokens ni latencia)
Puedes decir o escribir directamente:
- `"baja"` / `"sube"` / `"scroll abajo"`
- `"nueva pestaña"` / `"siguiente pestaña"` / `"cierra pestaña"`
- `"copia"` / `"pega"` / `"deshacer"` / `"enter"`
- `"abre bloc de notas"` / `"abre calculadora"` / `"abre explorador"` / `"abre paint"`
- `"limpia pantalla"` / `"borra dibujos"`
- `"para"` / `"detente"` / `"stop"`

---

## 🛡️ Seguridad y privacidad

- **Confirmación antes de acciones sensibles**: antes de eliminar archivos, realizar pagos, escribir contraseñas o ejecutar comandos destructivos, SkyDive pausa y muestra una barra de **Aprobar / Cancelar**.
- **Invisibilidad para la propia IA (`WDA_EXCLUDEFROMCAPTURE`)**: la barra flotante y los dibujos en pantalla son visibles para ti, pero invisibles para la captura que ve la IA (evita bucles visuales).
- **Sin hooks globales invasivos**: usa `RegisterHotKey` + `GetAsyncKeyState` nativo de Windows, sin permisos de administrador.
- **No se registra lo que escribes**: el historial solo guarda un resumen del tipo de acción, nunca el texto completo escrito.

---

## 🧪 Desarrollo y pruebas

```bash
pip install -r requirements.txt pytest pyinstaller
pytest -v
python -m skydive --self-test
python scripts/build_windows.py
```

El flujo de GitHub Actions (`.github/workflows/build-windows.yml`) ejecuta las pruebas unitarias, compila los ejecutables en un servidor real `windows-latest`, ejecuta `SkyDive-Windows-x64.exe --self-test` y publica los binarios en Releases automáticamente.

---

## Licencia
MIT
