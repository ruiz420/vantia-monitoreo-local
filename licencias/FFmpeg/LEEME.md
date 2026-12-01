# FFmpeg incluido en Vantia Monitoreo — licencia y código fuente

El instalador de Vantia Monitoreo (`Vantia-Monitoreo-2.1.9.3-Setup.exe` y versiones posteriores) incluye estos dos programas de **FFmpeg**:

| Archivo dentro de la instalación | SHA-256 |
|---|---|
| `_internal\bin\ffmpeg.exe` | `05f4251bce9293c2ab492cb17ca7724a0ffd0d06c881ba2ee83b82a89c2fc740` |
| `_internal\bin\ffprobe.exe` | `51e0780cd881f83749b029ed716cbb841c2eac6289f418050f2f2961b158896b` |

- **Compilación:** `9.0-full_build-www.gyan.dev`, publicada por Gyan Doshi en https://www.gyan.dev/ffmpeg/builds/. Copyright (c) 2000-2026 the FFmpeg developers.
- **Licencia:** **GNU General Public License, versión 3** (GPLv3). La compilación está configurada con `--enable-gpl --enable-version3`. El texto completo de la licencia está en [`COPYING.GPLv3.txt`](COPYING.GPLv3.txt).
- **Sin modificaciones:** Vantia distribuye estos binarios tal como los publica gyan.dev. FFmpeg es un programa independiente que Vantia ejecuta como proceso separado (para extraer audio y para cortar o convertir video). Las condiciones de uso de Vantia **no** se aplican a FFmpeg: la GPLv3 le concede sus propios derechos, que nada en Vantia limita. Puede reemplazar `ffmpeg.exe` y `ffprobe.exe` por otra compilación compatible.

## Código fuente correspondiente

Conforme a la sección 6 de la GPLv3:

1. **FFmpeg:** el código fuente exacto de esta compilación es el *commit* `d32b387f2b0a484599d4587d651891f0c63c4238` (versión 9.0) del repositorio oficial de FFmpeg.
   - **Copia alojada junto al instalador:** `FFmpeg-fuente-9.0-d32b387f2b.tar.gz` (17,3 MB) en los *Assets* del release [v2.1.9.5](https://github.com/ruiz420/vantia-monitoreo-local/releases/tag/v2.1.9.5). SHA-256: `8a830a34bfaf98514b5d45cf6c01b1fe78b38d5e4c10eab0de2531b783c15f90`.
   - **Origen:** https://github.com/FFmpeg/FFmpeg/commit/d32b387f2b
2. **Configuración y bibliotecas:** la línea de configuración completa está en [`ffmpeg-version.txt`](ffmpeg-version.txt). La lista de bibliotecas externas enlazadas, con su versión exacta, está en [`README-compilacion-gyan.txt`](README-compilacion-gyan.txt) (sección *release-full external libraries' versions*). Ambos archivos son los que acompañan a esta compilación. El código de cada biblioteca está publicado por su proyecto con ese número de versión o *commit*.
3. **Solicitud directa:** si alguno de esos enlaces deja de estar disponible o necesita el código fuente completo en un solo paquete, ábrala como solicitud en https://github.com/ruiz420/vantia-monitoreo-local/issues. Se le entregará sin costo, distinto del razonable de envío si lo hubiera, durante **al menos tres años** desde la última vez que se distribuya un instalador con esta compilación.

## Otros componentes

El instalador también incluye otros componentes de terceros con sus propias licencias (Python, Playwright, Chromium, PyAV, OpenCV, faster-whisper, RapidOCR, entre otros). Sus licencias y avisos van dentro de la instalación, en la carpeta `licencias\` (índice en `AVISOS_DE_TERCEROS.txt`, también en el menú Inicio → «Licencias de terceros»). Esa carpeta la arma `packaging/licencias.py` al construir el instalador.
