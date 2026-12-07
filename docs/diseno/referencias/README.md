# Referencias de diseño

Bocetos HTML autocontenidos que sirven de referencia visual al implementar la interfaz. Se abren en el navegador; no forman parte de la app ni se sirven con ella.

| Fichero | Qué muestra | Estado |
|---|---|---|
| `hermes-connect.html` | Panel Hermes Connect: vínculo, matriz de enrutamiento por fábrica | Implementado en `TelegramPanel.tsx`; nombres ya en el glosario final (servicio Buzón, Mente de Billy) |
| `studio-principal.html` | Vista principal de Studio: cabecera única, chips de estado, servicios compartidos con Móvil como servicio | Implementado (cabecera «Fábricas de Billy», chips con glifo, parte de Billy, servicio Buzón) |
| `billy-avatar-y-paletas.html` | Avatar de Billy (tamaños, estados con la linterna) y comparación de paletas; la elegida es la A | Implementado en `BillyAvatar.tsx`; formalizado en la guía |
| `guia-voz-y-componentes.html` | Propuesta para completar la guía: voz (interfaz y Billy), escalas de tipografía, espaciado, radios y movimiento, componentes base y Studio aplicado; ocho decisiones numeradas | Aprobado el 2026-11-17 y pasado a la guía (secciones 2, 7, 8 y 9) |
| `cajon-de-fabrica.html` | Rediseño del cajón de fábrica con Billy: tres variantes de cabecera con el color de la fábrica, zona «Ahora» como voz de Billy, cinco formas de mostrar los pasos (círculos, cinta, anillo, vertical con detalle, barras) y secciones con menos cajas (Editorial, Reacción Rápida, Buzón; cuatro estados) | Cabecera C elegida el 2026-11-17 y Billy como voz de «Ahora»; pasos: barras mejoradas (opción 5); implementado en `FactoryDrawer`; cambiaría la guía (Billy en el cajón) |
| `botones-con-personalidad.html` | Tres familias de botones (Tecla con canto inferior, Piloto con lámpara, Casco con ámbar = lo pide Billy) sobre superficie clara, oscura y voz de Billy, con estados y «trabajando» | Propuesta pendiente de elegir; cambiaría la sección de botones de la guía |
| `cajon-buzon-ajustes.html` | Zona principal del cajón del Buzón: vínculo con lámpara, matriz por fábrica (filas o mesa de canales) y briefing con vista previa de Telegram | Propuesta pendiente de elegir; añadiría a la guía el patrón de zona principal de un servicio |
| `cajon-mente.html` | Mente en superficie clara: confianza como anillo, estados con glifo, orígenes como filtro y reglas como fichas (cronología o expedientes) | Propuesta pendiente de elegir |
| `mente-contexto.html` | Mente como registro de auditoría: «Ver por qué» con siete grupos de contexto (Perfil, Campaña, Investigación, Lección, Corrección, Límite, Material), etiquetas que abren el texto exacto enviado, y vista «Contexto» con resultados por elemento; incluye glosario | Aprobado e implementado en `mind/*` (bloque K) |
| `programacion-fabricas.html` | Selector de horario junto al interruptor «Automático» (Editorial, Stories, Reciclaje, Radar): tres variantes (segmentado y chips, frase, tira de 14 días), semana que planifica el Editorial, frecuencias no permitidas, aviso de «algo sin revisar» con vista previa de Telegram, fallo al guardar y hoja inferior en móvil | Aprobado el 2026-11-24 (variante C, abrir al activar, frecuencias no permitidas ocultas, aviso de algo sin revisar); cambio `programacion-fabricas` |
| `publicaciones-pasadas.html` | Qué hacer con una publicación cuya hora ya pasó al aprobar una propuesta: bloque de decisión (omitir, siguiente hueco, otra fecha, publicar ahora) en el Studio y el Planner, flujo en Telegram con fecha escrita `DD/MM HH:MM`, aviso del hueco movido y hoja en móvil | Propuesta pendiente de aprobar; cambio `programacion-fabricas` (bloque F2) |

Los datos son de ejemplo. Si un boceto y la guía de estilo se contradicen, manda la guía.
