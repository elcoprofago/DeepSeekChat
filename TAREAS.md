# Tareas del usuario

## Pendientes

- [ ] **5.** Probar Inkling 2 Mini en CodeAgent 1.0.0.24: en el selector de modelos elegir
  «Inkling-2-Mini-UD-Q4_K_M-mainline» y pedirle algo de código. La primera carga tarda 1 a 2 minutos; después
  responde a unos 10 tokens por segundo (más lento que Qwen, pero razona más directo). Si sale un error, sacale
  una captura.

- [ ] **6.** Probar el diseñador de ventanas en CodeAgent 1.0.0.27 (cerrá y volvé a abrir CodeAgent; en el pendrive,
  primero `Actualizar.bat`):
  1. «📁 Abrir carpeta…» y elegí la de un programa tuyo en Python con ventana (conviene empezar por uno chico).
  2. Botón «🎨 Diseñador» → elegí el `.py` que abre la ventana. También sirve pedirlo en el chat: «abrí la ventana
     de mi programa en el diseñador».
  3. Pedí cambios en el chat, por ejemplo «poné más ancho el botón Guardar» o «agregá un botón Imprimir al lado».
     Tienen que verse en la ventana al momento.
  4. Hacé clic en un control y pedí algo con «este» en el campo «Pedile a CodeAgent» del panel del diseñador.
  5. Decí «pasalo al código»: CodeAgent muestra qué líneas cambia, pide permiso y reabre el programa ya cambiado.

  Si entiende mal un pedido, anotá acá qué le pediste y qué hizo.

- [ ] **7.** Probar el diseñador del pendrive (CodeAgent 1.0.0.28) en otra PC, con internet y sin Python instalado:
  1. Abrí CodeAgent desde el pendrive, «📁 Abrir carpeta…» y elegí la de un programa que use bibliotecas (por ejemplo
     una copia de Micedear llevada a esa PC).
  2. Botón «🎨 Diseñador» → elegí el `.py`. Tiene que avisar qué bibliotecas faltan y ofrecer instalarlas: decí que sí y
     aprobá el comando. En el pendrive puede tardar varios minutos.
  3. Al terminar tiene que abrirse la ventana del programa. La próxima vez, en cualquier PC, abre directo.

  Si algo falla, sacale una captura.

## Hecho

- [x] **4.** Probar el botón «📊 Monitor GPU» de CodeAgent 1.0.0.23 desde la PC (el ícono de siempre, no el
  pendrive): la primera vez escribe abajo «bajando gputaskman…» y en unos segundos abre la consola negra con el
  monitor; las siguientes veces abre de inmediato. Se cierra con la tecla `q`. Desde el pendrive ya funcionó
  (16/11/2026). — Funciona desde la PC y desde el pendrive (16/11/2026).
- [x] **1.** Probar imágenes en CodeAgent 1.0.0.18: botón del clip → elegir una captura con texto → preguntar
  «¿qué dice?». Con DeepSeek tiene que contestar usando el texto leído (OCR). Con Claude u OpenAI, además, ve la
  imagen. — Marcada cumplida por el usuario (registrada el 16/11/2026).
- [x] **2.** Probar «sin razonar»: elegir DeepSeek-V4-Pro o Flash, en el desplegable de esfuerzo elegir
  «sin razonar» y mandar un pedido: la respuesta tiene que salir sin el bloque de razonamiento. — Marcada
  cumplida por el usuario (registrada el 16/11/2026).
- [x] **3.** Probar el tema Warlords en CodeAgent 1.0.0.20: Configuración → Tema → «Warlords», Guardar. Solo el
  panel de respuestas cambia. — Marcada cumplida por el usuario (registrada el 16/11/2026).
