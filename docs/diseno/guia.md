# Guía de Estilo y Sistema de Diseño — SocialLab

> **Fuente canónica de diseño en SocialLab.**  
> Esta guía define las superficies, tokens, estados, componentes base, voz, identidad de Billy y el protocolo de skills de diseño. Los agentes (Claude, Antigravity, Codex) y desarrolladores deben seguirla estrictamente; ningún archivo externo ni boceto la contradice.

---

## 1. Filosofía y Superficies (Paleta "Observatorio sin acento")

SocialLab utiliza un lienzo oscuro inmersivo (`--sl-canvas`), reservando las superficies claras exclusivamente para las áreas donde el usuario opera directamente (fábricas, Sala de Revisión y lectura de piezas).

> [!NOTE]
> Todos los tokens de esta guía están definidos en `frontend/src/index.css`, el único fichero donde se escriben valores de color.

| Superficie | Token | Valor | Uso |
|---|---|---|---|
| **Lienzo** | `--sl-canvas` | `#080c18` | Fondo global de la aplicación. |
| **Barras y Paneles** | `--sl-bar` | `#121827` | Barras de navegación, cabeceras fijas y paneles laterales opacos (sin translucidez al hacer scroll). |
| **Papel Frío** | `--sl-paper` | `#f3f4f8` | Superficie clara secundaria (gris-papel frío, no crema cálido). |
| **Tarjeta Operativa**| `--sl-card` | `#ffffff` | Superficie clara donde se redacta o revisa contenido. |
| **Tinta Oscura** | `--sl-ink` | `#14151f` | Texto principal sobre superficies claras (`--sl-card`, `--sl-paper`). |
| **Tinta Atenuada** | `--sl-ink-muted` | `#6b7080` | Texto secundario o metadatos sobre superficies claras. |
| **Píldora / Botón Claro**| `--sl-pill` | `#14151c` | Píldoras de destino y botón primario sobre superficies claras. |
| **Texto Claro** | `--sl-text` | `#f0f2f8` | Texto principal sobre fondo oscuro. |
| **Texto Atenuado** | `--sl-text-muted` | `rgba(255, 255, 255, 0.55)` | Texto secundario sobre fondo oscuro. |
| **Texto Tenue** | `--sl-text-dim` | `rgba(255, 255, 255, 0.35)` | Deshabilitados y placeholders sobre fondo oscuro. |
| **Acción Primaria**| `--sl-action-bg` / `ink` | `#f1f3f8` / `#0d1016` | Botón primario de acción sobre fondo oscuro. |
| **Enlace Global** | `--sl-link` | `#e2e8f0` | Color neutro para enlaces sobre fondo oscuro (sustituye al morado `#a5b4fc`). Sobre superficie clara el enlace usa `--sl-ink` con peso 600, declarado en el CSS del componente. |
| **Identidad de fábrica** | `--sl-violet*`, `--sl-teal*`, `--sl-sky*` | Editorial `#8b5cf6`, Sala de Revisión `#14b8a6`, Buzón `#38bdf8` | Color propio de una fábrica o servicio (cubo, icono del cajón, acento de su fila). Solo identifica; no es acento de interfaz ni se usa en botones, enlaces o estados. Editorial es el único violeta permitido; el resto de fábricas conservan su color. |
| **Borde** | `--sl-border` / `--sl-border-strong` / `--sl-border-ink` | `rgba(255, 255, 255, 0.08)` / `rgba(255, 255, 255, 0.18)` / `rgba(20, 21, 31, 0.14)` | Borde de 1 px sobre oscuro / sobre oscuro que debe destacar (cabecera) / sobre superficie clara. |

### Reglas de Delimitación y Jerarquía
1. **Borde O Sombra, nunca ambos:** Los elementos se delimitan por un borde sutil (`1px solid var(--sl-border)`) **o** por una elevación suave, nunca forzando ambos a la vez.
2. **Un botón primario por zona:** cada zona (cabecera, parte de Billy, tarjeta, modal) tiene como mucho **un** botón primario; puede haber dos a la vista si están en zonas distintas. La cabecera conserva el suyo; el parte de Billy solo muestra el suyo cuando Billy necesita algo del usuario. Las demás acciones son secundarias o terciarias.

---

## 2. Estados (Color + Forma)

**El estado NUNCA se comunica únicamente por color.** Cada estado tiene un glifo de forma propia, que acompaña siempre a un texto o a una cifra.

| Estado de una fábrica | Token | Valor | Glifo | Billy | Significado |
|---|---|---|---|---|---|
| **En marcha** | `--sl-ok` | `#22c55e` | Círculo relleno, pulsa | `working` | Billy está fabricando; el usuario no tiene que hacer nada. |
| **En espera** | `--sl-wait` | `#3b82f6` | Anillo hueco | `idle` | Sin trabajo ahora; hay una próxima hora programada. |
| **Por revisar** | `--sl-attn` | `#f59e0b` | Rombo relleno | `waiting` | Hay una pieza o una decisión que depende del usuario. |
| **Con fallo** | `--sl-fail` | `#ef4444` | Triángulo | `failed` | Algo no ha salido; se dice la causa. |
| **Pausada** | `--sl-off` | `#8a90a0` | Dos barras | `idle` | La ha parado el usuario. Gris: no es un aviso. |

- El ámbar es exclusivo de «por revisar»; una fábrica pausada nunca lo usa.
- Un chip de estado con cifra 0 se atenúa pero no desaparece.
- Correspondencia única: «en espera» es Billy en reposo (`idle`); Billy `waiting` significa que espera al usuario, no que la fábrica esté en espera.

---

## 3. Identidad de Billy (Mascota y Agente)

Billy es el capataz y la voz del sistema. Sustituye cualquier referencia histórica visible al nombre "Hermes".

### Componente `BillyAvatar` (`size`, `state`, `label?`)
* **Colores oficiales:**
  * Cabeza: `--sl-billy-head` (`#2b303d`)
  * Casco: `--sl-billy-helmet` (`#fbbf24`)
  * Visera: `--sl-billy-brim` (`#f59e0b`)
* **Estados y Expresiones** (correspondencia con los estados de fábrica en la sección 2):
  * `idle`: linterna apagada (gris), rostro tranquilo. Nombre accesible «Billy: en reposo».
  * `working`: linterna verde con halo, ojos contentos. «Billy: trabajando».
  * `waiting`: linterna ámbar, mirada hacia arriba; espera al usuario. «Billy: esperando».
  * `failed`: linterna roja, expresión preocupada con gota. «Billy: fallo».
  * Accesibilidad: `role="img"` con `aria-label="Billy: <estado>"`.
* **Variante pequeña (`size <= 28px`):**
  * Ojos representados como puntos limpios, **sin boca ni mejillas** (evita manchas visuales a baja resolución).
  * Acompañado del **glifo de estado** adyacente (sección 2), porque la lente no es distinguible a 24px.

---

## 4. Glosario de Nombres Visibles (AD-7)

Queda prohibido mostrar el nombre "Hermes" al usuario final.

| Término anterior | Término oficial visible |
|---|---|
| Hermes (agente en frases) | **Billy** |
| Hermes Studio / Título de página | *(Sin título de página; la sidebar dice Studio)*. Cabecera: **Fábricas de Billy** |
| Hermes Mind | **Mente de Billy** |
| Hermes Connect / Hermes Móvil | **Buzón** (subtítulo: "Avisos y aprobaciones por Telegram") |
| Fábricas de Hermes | **Fábricas de Billy** |
| Hermes en el chat | **Billy en el chat** |
| Planta, Planta de Talleres, Planta de fabricación, Estudio | **Studio** (el lugar; sin traducir) |
| Taller, talleres | **Fábrica**, fábricas (cada línea: Editorial, Reacción Rápida, Aprendizaje, Radar…) |

### Glosario del contexto de una decisión

Lo que el agente recibe para decidir se nombra siempre con estos siete grupos (la Mente los usa en «Ver por qué» y en la vista «Contexto»). No se usan «influencia», «directiva» ni «regla de marca» en pantalla.

| Grupo | Qué es | Quién decide |
|---|---|---|
| **Perfil** | Tono, audiencia, pilares y guía de estilo de la cuenta | Tú |
| **Campaña** | Enfoque del mes, foco de la semana, hitos y modo (personal o comercial) | Tú |
| **Investigación** | Lo que el Radar descubrió del algoritmo y el nicho y tú aprobaste (antes «directiva») | Radar propone, tú apruebas |
| **Lección** | Conclusión medida sobre el rendimiento de tus posts | Aprendizaje |
| **Corrección** | Norma que Billy aprendió de una corrección tuya (antes «regla de marca»); se crea con «Corregir a Billy» | Tú |
| **Límite** | Frases vetadas, longitudes y controles de calidad | Tú / sistema |
| **Materia prima** | Tema, extracto, ángulo elegido y ejemplos tuyos que entran al paso (como la primera columna de Studio) | Tú / paso anterior |

Con varios elementos, la etiqueta lleva el número delante: «2 lecciones», «3 correcciones». «Contexto» es la vista que lista lo vigente con sus resultados; «Contexto recibido» es el paraguas de lo que entró en un paso.

> **Excepciones técnicas:** Se mantienen identificadores internos en código, rutas API (`/hermes/*`), nombres de tablas en BD, ramas git y logs históricos. Solo cambia el texto legible para el usuario.

---

## 5. Reglas Técnicas de Maquetación y Bootstrap 5.3

1. **NO Tailwind CSS:** Queda terminantemente prohibido el uso de Tailwind.
2. **Archivos CSS con alcance por componente:** Cada nuevo componente React crea su propio `<ComponentName>.css` importado en el `.tsx` con clases prefijadas (ej. `.pc-card`, `.st-panel`).
3. **Clases Bootstrap prohibidas en ficheros del cambio (AD-5):**
   * Prohibido: `bg-white`, `bg-light`, `btn-primary`, `btn-outline-primary` en los ficheros creados o modificados por este cambio.
   * Motivo: Reintroducen colores azules y blancos descontrolados de Bootstrap que violan el tema oscuro.
   * Permitido de Bootstrap: Grid (`row`, `col-*`), espaciado (`p-*`, `m-*`, `gap-*`), flexbox (`d-flex`, `align-items-center`) y visibilidad responsiva (`d-none`, `d-md-block`).
4. **Colores Hexadecimales:** Prohibidos códigos hexadecimales (`#...`) fuera de `frontend/src/index.css`. Se permiten transparencias funcionales con `rgba(...)` existentes si consumen tokens o valores neutros aprobados.
5. **Bootstrap con tokens solo bajo `.sl-theme`:** la clase `.sl-theme` (definida en `index.css`) hace que los componentes de Bootstrap que contiene (`card`, `form-control`, `modal`, `text-muted`, `border`) usen los tokens oscuros. Se pone en el contenedor de la interfaz nueva. No se aplica a toda la app: las pantallas claras sin migrar (zonas de fabricación, Registro, Perfil) dependen de los colores por defecto de Bootstrap y quedarían ilegibles.
6. **Regla del Degradado de Instagram:**
   * El degradado de marca de Instagram (`#833ab4 → #fd1d1d → #fcb045`) solo se utiliza para elementos vinculados directamente con la identidad de Instagram (icono de cuenta vinculada, previsualización de feed). Prohibido usarlo como fondo de botones o tarjetas generales del sistema.

---

## 6. Protocolo y Ciclo de Skills de Diseño

Para evitar el "AI slop" y garantizar la disciplina de código en SocialLab y en proyectos futuros, se define el siguiente ciclo de herramientas y roles:

```mermaid
flowchart LR
    subgraph Fase1 ["1. Exploración & Layout"]
        BOC["bocetos (effective-html)<br/>docs/diseno/referencias/*.html"]
        FD["frontend-design<br/>(Criterio estético & jerarquía)"]
        FD --> BOC
    end

    subgraph Fase2 ["2. Especificación & Contrato"]
        PRO["/opsx-propose<br/>Cita boceto + tokens en design.md"]
        SPEC["specs/*/spec.md<br/>Contrato funcional"]
        BOC --> PRO
    end

    subgraph Fase3 ["3. Construcción & Blindaje"]
        ADV["adversarial-tests<br/>(Tests rojos en tests.lock)"]
        RAT["test_design_tokens_ratchet.py<br/>(Línea base sin hex sueltos - Tarea A1)"]
        IMP["Implementación React + CSS<br/>(Solo tokens --sl-*)"]
        ADV --> IMP
        RAT --> IMP
    end

    subgraph Fase4 ["4. Verificación"]
        VER["ui-ux-analyzer (Playwright)<br/>Capturas multidispositivo + ratchet verde"]
    end

    Fase1 --> Fase2 --> Fase3 --> Fase4
```

### Dónde está cada skill para cada agente

| Skill | Claude Code | Antigravity y Codex | Quién la exige |
|---|---|---|---|
| `guia-diseno` | `.claude/skills/guia-diseno` | `.agents/skills/guia-diseno` (symlink) | `/opsx-propose`, `/opsx-apply`, `/opsx-verify`, reglas de frontend |
| `bocetos` | comando `/boceto` | `.agents/skills/bocetos` (symlink) | `/opsx-explore` (lo ofrece) y `/opsx-propose` (obligatorio en pantalla nueva o cambio de layout) |
| `frontend-design` | plugin `frontend-design@claude-plugins-official` | `.agents/skills/frontend-design` (copia local, ver `VENDORED.md`) | `bocetos` y `/opsx-apply` en UI nueva o rehecha |
| `adversarial-tests` | `.claude/skills/adversarial-tests` | `.agents/skills/adversarial-tests` (symlink) | tareas `[boilerplate]` de tests |
| `ui-ux-analyzer` | agente `.claude/agents/ui-ux-analyzer.md` | no aplica (Verify es de Claude) | `/opsx-verify` cuando el cambio añade o rehace una pantalla |

### Roles de las Skills en el Ciclo:
1. **`frontend-design` (Mentalidad / Art Direction):**
   * Impide que los agentes elijan soluciones perezosas o genéricas.
   * Obliga a elegir un tono estético claro, jerarquías afiladas y composiciones con ritmo antes de codificar.
2. **`bocetos` (`effective-html` / Fat Artifacts):**
   * La herramienta de exploración obligatoria para nuevas pantallas.
   * Genera archivos HTML interactivos y autocontenidos en `docs/diseno/referencias/<nombre>.html` con datos reales de SocialLab.
   * Se prueban haciendo doble clic en local sin necesidad de compilar React ni levantar Vite.
3. **`guia-diseno` (Gobernanza y Consulta):**
   * Skill que canaliza a todos los agentes hacia este documento.
4. **`design_tokens_ratchet` (Control de Calidad Automático — Tarea A1):**
   * Test automatizado en `backend/tests/test_design_tokens_ratchet.py` contra `docs/diseno/baseline-colores.json`.
   * Vigila que no aumenten los hex ni los morados fuera de `index.css` (si bajan, pide actualizar la línea base) y que los ficheros del cambio no usen clases prohibidas.
5. **`ui-ux-analyzer` (Auditoría visual con Playwright):**
   * Toma capturas antes y después en móvil (375px), tablet (768px) y escritorio (1440px) para validar fidelidad y paridad visual antes del archive.

---

## 7. Escalas

Aprobadas por el usuario el 2026-11-17 (boceto `referencias/guia-voz-y-componentes.html`). Definidas en `index.css`.

### Tipografía
Una sola familia, **Plus Jakarta Sans**. Seis tamaños, tres pesos (400, 600, 700). **Mínimo 12 px.** **Sin mayúsculas sostenidas** (`text-transform: uppercase` prohibido en ficheros del cambio): la jerarquía se hace con peso y tamaño. Cifras tabulares en contadores.

| Token | Tamaño | Uso |
|---|---|---|
| `--sl-fs-2xl` | 1.75rem (28) / 700 | Título de página |
| `--sl-fs-xl` | 1.25rem (20) / 700 | Título de sección y de modal |
| `--sl-fs-lg` | 1rem (16) / 600 | Nombre de fábrica, mensaje de Billy |
| `--sl-fs-md` | 0.875rem (14) / 400 | Texto base |
| `--sl-fs-sm` | 0.8125rem (13) / 600 | Botones, etiquetas de campo |
| `--sl-fs-xs` | 0.75rem (12) / 400 | Metadatos, chips, pies |

### Radios: la forma dice qué es
| Token | Valor | Significado | Uso |
|---|---|---|---|
| `--sl-radius-control` | 8px | Se pulsa | Botón, campo, celda |
| `--sl-radius-card` | 12px | Contiene | Tarjeta pequeña, cubo de fábrica, cabecera |
| `--sl-radius-panel` | 16px | Agrupa | Fila de fábrica, panel, modal |
| `--sl-radius-pill` | 999px | Informa | Chip de estado, píldora de destino |

**Los botones no son píldoras.** La píldora queda para estado y destino. (Los `--sl-radius-sm` locales de Settings, Planner y Analytics no se tocan hasta su migración.)

### Espaciado (base 4)
`--sl-space-1` 4 (dentro de un chip) · `-2` 8 (icono y texto, entre botones) · `-3` 12 (dentro de una tarjeta) · `-4` 16 (relleno de tarjeta y panel) · `-5` 24 (entre bloques) · `-6` 32 (margen de página) · `-7` 48 (entre secciones). Las utilidades de Bootstrap `p-1..5` (4, 8, 16, 24, 48) son compatibles.

### Elevación y movimiento
- Sin sombra en la página: claro sobre oscuro ya delimita; entre oscuros, borde de 1 px.
- Una sola sombra, `--sl-shadow-pop` (`0 18px 48px rgba(0, 0, 0, 0.55)`), para lo que flota: modal, cajón, menús.
- `--sl-dur-fast` 120 ms al pasar o pulsar; `--sl-dur-open` 200 ms al abrir o cerrar. Solo como respuesta a una acción.
- Única animación continua: el pulso de «en marcha» (glifo y linterna). Se desactiva con `prefers-reduced-motion`.
- Foco visible siempre: contorno de 2 px, separado 2 px (claro sobre oscuro, tinta sobre claro).

---

## 8. Componentes base

| Componente | Regla |
|---|---|
| **Botón** | Tecla con lámpara, paleta «Señal»: altura 36 (30 en tamaño pequeño), radio 8, texto 13/700, **canto inferior de 3 px que se hunde al pulsar** y **lámpara de 8 px** a la izquierda que se enciende al pasar el ratón o enfocar. Primario: `--sl-key-ink` (azul noche) sobre claro y `--sl-action-bg` sobre oscuro. Secundario: blanco con contorno. Aprobar: `--sl-key-ok` (lima) con texto `--sl-key-ok-ink`. Descartar: contorno `--sl-key-danger` con lámpara roja; relleno solo dentro del modal que confirma. Lo que Billy te pide: ámbar casco (`--sl-billy-helmet`), porque el ámbar significa «te toca a ti». Estados: al pasar, foco, pulsado (se hunde), desactivado (opacidad .45) y trabajando (indicador + verbo en gerundio, no se puede volver a pulsar). **El azul no es de botón**: es el estado «en espera». Referencia: `botones-con-personalidad.html` (A+B, Señal). |
| **Chip de estado** | Píldora de 28 de alto: glifo + cifra + texto. Si lleva a un servicio es un `<button>`. |
| **Píldora de destino** | Píldora `--sl-pill` con nombre y subtítulo. No se pulsa. |
| **Tarjeta operativa** | `--sl-card`, radio 16, donde el usuario escribe o revisa. Dentro, celdas `--sl-paper` de radio 8. Nunca una tarjeta dentro de otra del mismo tono. |
| **Panel oscuro** | `--sl-bar`, borde 1 px, radio 16: servicios, ajustes, información que solo se lee. |
| **Cabecera** | Opaca (`--sl-bar-raised`, un paso más clara que `--sl-bar`), borde `--sl-border-strong` y `--sl-shadow-pop` para separarse del fondo, con Billy pequeño, título, hora de actualización, chips de estado y como mucho dos acciones. |
| **Cajón de fábrica** | Cabecera oscura (`--sl-bar-raised`) con resplandor del color de identidad de la fábrica, título, descripción y chip «Billy · estado». «Ahora» es la voz de Billy: **Billy dentro de la burbuja**, con el mismo tamaño (56 px) y patrón que el parte de Studio; la burbuja es neutra en reposo y trabajando, `--sl-attn-soft` cuando te toca a ti y `--sl-fail-soft` en fallo. Las fases son barras de 10 px con glifo y nombre debajo (hecho: check verde; en marcha: relleno parcial con rayas; te toca: rombo ámbar; fallo: triángulo rojo) y la línea «Fase N de M» (o «Sin empezar»); «Revisión» es siempre la última fase y solo se marca ámbar si la sesión espera revisión. Secciones separadas por espacio y filete, sin cajas anidadas; los pasos de Fabricación son una línea de tiempo vertical. Referencia: `cajon-de-fabrica.html` (cabecera C, pasos 5). |
| **Zona principal de un servicio (Buzón)** | Un servicio no tiene fases ni pestañas de fase: solo «Ajustes» y «Mente». Cada sección lleva cabecera con icono y una línea que explica para qué sirve. Un elemento por fábrica con su color de identidad; cuando hay 2–4 opciones se usa un **selector de posiciones** (mesa de canales: raíl con mando y un único punto en la posición intermedia) en lugar de un desplegable. Los ajustes de detalle (destino, «Solo si falla») se abren bajo el elemento. Los ajustes que producen un mensaje enseñan **la vista previa de cómo llega**. Referencia: `cajon-buzon-ajustes.html` (canales). |
| **Decisión de la Mente** | Sin contenedor: glifo y verbo en el color del **tipo de decisión** (Creó violeta, Sugirió ámbar, Eligió azul, Consultó gris, Descartó/anulada rojo; nunca el color de la pieza), anillo de confianza (verde ≥ 80, ámbar 50–79, rojo < 50), estado con glifo y texto, orígenes como chips. **Solo la imagen asociada va en una ficha** con borde. Los estados son los reales: registrada, aceptada, revertida (anulada), sugerencia, auto-aplicada, descartada. Referencia: `cajon-mente.html` (F, color 1). |
| **Contexto de una decisión (Mente)** | «Ver por qué» muestra solo los grupos que el paso recibió, como chips con el número delante («2 lecciones», «3 correcciones») y una línea gris «No recibió: …». Pulsar un chip abre el **visor** (hoja inferior): una pestaña por grupo recibido y, dentro, cada elemento como desplegable con el texto exacto enviado (el primero abierto; Escape o el scrim lo cierran; «Copiar texto»). Decisiones anteriores al registro muestran «Contexto no registrado…». Anillo de confianza solo donde se mide; si no, un punto con el color del tipo. Selector «Decisiones \| Contexto»: la vista «Contexto» lista Investigaciones, Lecciones y Correcciones con «Entró en N decisiones · X bien · Y mal» y marca `▲ Acaba mal…` si más de la mitad acaba mal. **Acciones del visor** según el grupo: Corrección → «Desactivar»/«Reactivar»; Lección → «Descartar» (pide confirmación: «Si los datos cambian de tendencia, volverá a aparecer»). **Conflictos**: una corrección que contradice una norma activa se guarda inactiva y «Corregir a Billy» avisa y pide resolver con «Sustituir» o «Mantener las dos»; «Cancelar» borra la corrección nueva, así que no va en rojo relleno y abre una confirmación («¿Descartar esta corrección?», «Conservar» / «Descartar corrección»); mientras no se resuelva sigue pendiente. Una decisión no tiene pantalla de detalle propia (se retiró la órbita heredada del antiguo Hermes Mind): pulsar la tarjeta no abre nada, «Ver por qué» y el visor lo explican todo, y «Corregir a Billy» es un panel del visor (campo, aviso de conflicto y «Regenerar esta pieza»); «Revertir» vive en la tarjeta de los ajustes automáticos. «Ver razón» desde la Fábrica o la Revisión abre la Mente con esa decisión resaltada y su «Ver por qué» desplegado. «Ver qué falló» abre la Mente con un aviso que nombra el paso y el momento («Falló en «Secuencia» · hace 20 d»), la causa y «Reintentar», y resalta la última decisión de ese paso si la hubo. Referencia: `mente-contexto.html`. |
| **Parte de Billy** | Tarjeta clara bajo la cabecera de Studio: avatar de Billy con su estado, lo que dice y, solo si necesita algo del usuario, un botón primario. Sustituye al aviso «Tienes N decisiones pendientes». |
| **Modal de confirmación** | Superficie clara, `--sl-shadow-pop`, se cierra con Escape y devuelve el foco. La acción segura va a la izquierda y recibe el foco al abrir. |

---

## 9. Voz

Aprobada por el usuario el 2026-11-17. Hay dos voces y nunca se mezclan en el mismo mensaje.

### La interfaz
- **Correcta e impersonal, pero natural**, no burocrática: «Listo», «Vuelve a intentarlo». **Sin bromas**: un botón se lee cientos de veces.
- Tuteo, español neutro, mayúscula solo inicial. Sin exclamaciones, sin emojis, sin disculpas.
- **Botón = verbo + objeto** («Aprobar pieza»). El aviso posterior repite el verbo («Pieza aprobada»).
- **Error = qué no ha pasado + qué hacer**, en palabras del usuario: «No se ha guardado la publicación. Vuelve a intentarlo.» Prohibido empezar por «Error», y prohibido el vocabulario técnico (backend, servidor, token, API).
- **Vacío = qué aparecerá aquí + cómo conseguirlo.**
- **Confirmación destructiva**: la pregunta nombra la acción («¿Descartar esta pieza?») y el botón la repite («Descartar pieza»); la salida segura es otro verbo («Conservar»). Nunca «Sí», «No» ni «Aceptar».

### Billy
- **Personal y coloquial, en primera persona, con un toque de humor de obra** acorde con su casco: «Estoy liado con…», «Todo recogido por aquí».
- Tres límites: **un solo guiño por mensaje**; **el guiño nunca sustituye al dato** (fábrica, paso, cifra); **sin humor cuando falla o cuando pide algo al usuario**: ahí es claro y directo.
- **Solo habla de su trabajo**: el parte de Studio, la zona «Ahora» de cada cajón de fábrica, la Mente, Telegram (Buzón), los estados vacíos de una fábrica y los fallos de fabricación. No habla en formularios, ajustes, inicio de sesión ni errores de red: eso es la interfaz.
- **No promete lo que la app no hace** ni cita datos que no tiene (plazos, avisos futuros, porcentajes).

### El parte de Billy: plantillas
Solo usa lo que devuelve el estado de Studio: fábrica, estado, paso (por su nombre), causa del fallo y número de decisiones y de piezas. Prioridad: fallo > por revisar > en marcha > reposo.

| Situación | Billy | Texto | Botón primario |
|---|---|---|---|
| Fallo | `failed` | «No he podido terminar {Fábrica}: me he quedado en «{Paso}». {Causa} Ábrela y lo reintento.» Si la causa es desconocida: «…No sé qué ha pasado. Ábrela y lo reintento.» | «Abrir {Fábrica}» |
| Por revisar | `waiting` | «Tengo {d} decisiones y {p} piezas esperándote.» Con un solo elemento se nombra la fábrica: «Tengo 1 pieza de Reacción Rápida esperándote.» | «Ver pendientes» |
| En marcha | `working` | «Estoy liado con {Fábrica}: voy por «{Paso}», paso {N} de {M}. En cuanto esté, lo tienes aquí.» | ninguno |
| Reposo | `idle` | «Todo recogido por aquí. No hay nada en marcha.» | ninguno |

### Causas de fallo de una fábrica
Las escribe el backend como frase neutra (sin primera persona, sin «Billy», sin empezar por «Error», sin decir qué hacer), para que sirvan tanto al parte de Billy como al cajón de la fábrica. Quien la muestra añade el qué hacer.

| Causa | Frase |
|---|---|
| Cuota | «Gemini no tiene cuota disponible ahora.» |
| Tiempo de espera | «Gemini ha tardado demasiado en responder.» |
| Gemini caído | «Gemini no está disponible ahora.» |
| Falta material | Dice qué falta: «No hay fotos nuevas en la carpeta de Drive.» |
| Respuesta ilegible | Dice qué no llegó: «La respuesta no traía ángulos legibles.» |
| Drive desconectado | «Drive está desconectado.» |
| Desconocida | «Ha fallado algo que no esperaba.» Nunca el error interno. |

### Vocabulario y formato
- **Studio** es el lugar; **fábrica**, cada línea; **pieza**, lo que sale. «Publicación» solo cuando ya está en Instagram. «Taller» y «planta» no aparecen en texto visible (los identificadores de código no cambian).
- **Buzón**, **Mente de Billy**, **Almacén**, **Sala de Revisión**, **Cola de Reciclaje**: con mayúscula, son lugares.
- Horas en 24 h («11:12»), fechas cortas («14 nov»), tiempo relativo hasta un día («hace 5 min»).

---

## 10. Cómo se traslada al resto de la app

La regla es la misma en todas partes: **lienzo oscuro, y superficie clara solo donde el usuario escribe o revisa contenido**. `guia-estilo-billy` aplica Studio; el resto migra por zonas, con el test de colores como contador.

| Zona | Pasa a superficie clara | Sigue oscuro | Cuándo |
|---|---|---|---|
| Studio | Parte de Billy, filas de fábrica, Sala de Revisión | Cabecera, servicios, Buzón, Mente | `guia-estilo-billy` |
| Planner y calendario | Editor de la pieza y detalle del post | Rejilla del calendario, filtros | Migración propia |
| Analytics y Dashboard | Nada: solo se lee | Todo; gráficas sobre oscuro | Migración propia (quitar el fondo morado) |
| Estrategia | Campos donde se redacta la estrategia | Resúmenes y referentes | Migración propia |
| Ajustes y acceso | Nada | Todo; sin Billy | Migración propia |

