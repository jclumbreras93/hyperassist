# Cumplimiento: RGPD y Reglamento de IA

> Documento técnico de un proyecto de demostración, revisado el 1 de diciembre de 2026. No es asesoramiento jurídico: en un despliegue real lo validaría el delegado de protección de datos o la asesoría legal.

## 1. Clasificación según el Reglamento de IA (UE 2024/1689)

| Pregunta | Respuesta para Hyperassist |
|---|---|
| ¿Práctica prohibida (art. 5)? | No. |
| ¿Alto riesgo (art. 6 y anexo III)? | No. Es un asistente interno de consulta documental, presupuestos en borrador y conciliación de facturas. No decide sobre empleo, crédito, acceso a servicios esenciales ni otros usos del anexo III. |
| ¿Obligaciones de transparencia (art. 50)? | Sí: los usuarios interactúan con una IA y reciben contenido generado por IA. |
| ¿Alfabetización en IA (art. 4)? | Sí, para el personal que la usa: documento de conceptos, avisos en cada respuesta y revisión humana obligatoria. |

**Calendario relevante** (tras el Ómnibus Digital sobre IA, Reglamento (UE) 2026/1744, en vigor desde el 27 de julio de 2026):

- Prohibiciones y alfabetización: aplicables desde el 2 de febrero de 2025.
- Transparencia del artículo 50: aplicable desde el 2 de agosto de 2026. El Ómnibus solo dio un periodo transitorio hasta el 2 de diciembre de 2026 para el marcado técnico (art. 50.2) de sistemas generativos ya comercializados.
- Alto riesgo del anexo III: aplazado al 2 de diciembre de 2027 (no aplica a este sistema).

## 2. Cómo se cumple el artículo 50 en el código

| Obligación | Implementación |
|---|---|
| Informar de que se interactúa con una IA | Campo `aviso_ia` en cada respuesta de `/ask` y `/agent/presupuesto`; la app y la documentación lo muestran. |
| Marcar el contenido generado de forma legible por máquina | Cabeceras HTTP `X-AI-Generated: true` y `X-AI-Provider` en todas las respuestas de los endpoints de IA. |
| Información pública del sistema | `GET /transparencia` (sin autenticación): finalidades, modelos, ubicación del tratamiento, limitaciones, conservación y contacto. |
| Supervisión humana | Los presupuestos son borradores con revisión de jefe de obra; las facturas con incidencias se bloquean y crean una tarea; ninguna decisión con efectos sobre personas es automática. |

## 3. RGPD

### Principios aplicados

| Principio (art. 5) | Implementación |
|---|---|
| Minimización | `app/privacy/pii.py`: antes de enviar texto al modelo se detectan DNI/NIE (con letra de control), teléfonos, emails, IBAN (módulo 97), tarjetas (Luhn), direcciones y nombres, y se sustituyen por marcadores (`[DNI_1]`). La correspondencia vive solo en memoria durante la petición. |
| Minimización en el almacenamiento | La solicitud del presupuesto se guarda **seudonimizada**. La auditoría guarda los **tipos** de dato detectados, nunca los valores. Los logs no contienen preguntas ni respuestas. La caché se indexa con la pregunta ya seudonimizada. |
| Limitación del plazo de conservación | `RETENTION_DAYS_METRICS` (365) y `RETENTION_DAYS_AUDIT` (730). `POST /admin/purgar` o una tarea programada los aplica. La caché de respuestas caduca a los 7 días. |
| Integridad y confidencialidad | Control de acceso por rol aplicado en la recuperación (un rol nunca recibe fragmentos que no puede ver), caché separada por rol, claves hasheadas, usuario sin privilegios en Docker. |
| Responsabilidad proactiva | Tabla `auditoria`: quién, cuándo, para qué (acción), qué proveedor y modelo, dónde se trataron los datos y qué tipos de datos personales había. `GET /admin/auditoria`. |

### Políticas configurables (`PII_POLICY`)

- `mask` (por defecto): seudonimizar y continuar.
- `block`: rechazar la petición si contiene datos personales (útil en una primera fase de implantación).
- `off`: sin control (solo para pruebas).

### Ubicación del tratamiento y encargados

| Configuración | Dónde se procesan los datos |
|---|---|
| `LLM_PROVIDER=mistral` con el endpoint global (`api.mistral.ai`) | Mistral no garantiza una ubicación concreta para este endpoint. |
| `LLM_BASE_URL=https://api.eu.mistral.ai/v1` | Endpoint regional europeo: procesamiento en centros de datos de la UE/AELC (1,1× el precio de lista; el coste calculado ya lo incluye). **Recomendado para producción.** |
| `LLM_PROVIDER=ollama` (`make local`) | En la propia máquina: los datos no salen. Para documentos especialmente sensibles. |

`GET /transparencia` y cada registro de auditoría indican la ubicación efectiva según la configuración.

Mistral AI actúa como encargado del tratamiento: en producción hace falta firmar su acuerdo de tratamiento de datos (DPA) y revisar su lista de subencargados.

### Facturas y albaranes de proveedores

Los documentos de proveedores contienen sobre todo datos de empresas (CIF), que no son datos personales. Si el proveedor es autónomo, su NIF sí lo es. Base jurídica: ejecución del contrato y obligaciones contables y fiscales. Por eso la extracción no seudonimiza el emisor: lo necesita para conciliar con el pedido. Para minimizar, se puede usar el endpoint europeo o el modelo local.

## 4. Qué faltaría en un despliegue real

- Evaluación de impacto (EIPD) si el volumen de datos personales de clientes lo justifica.
- Registro de actividades de tratamiento formal (art. 30) usando la información de `/transparencia` y de la auditoría.
- Detector de nombres más robusto (modelo NER en local) si los textos libres incluyen muchos nombres sin tratamiento ("cliente", "don"…).
- Identidad corporativa (OIDC) en lugar de API keys de demostración.
