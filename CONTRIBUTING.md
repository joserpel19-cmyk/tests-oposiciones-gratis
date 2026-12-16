# Contribuir a `tests-oposiciones-gratis`

¡Gracias por ayudar a mantener actualizado este directorio gratuito de tests y simulacros!

## Cómo puedes colaborar

1. **Reportar cambios normativos o erratas**: abre un *Issue* indicando el portal, la URL exacta del test y la referencia legal o guía oficial vigente.
2. **Proponer nuevas oposiciones, certificaciones o exámenes**: abre un *Issue* indicando país, organismo convocante y temario principal.
3. **Actualizar el directorio tras nuevos despliegues**: si se han publicado nuevos bancos o guías en alguno de los 6 portales, puedes regenerar el catálogo automáticamente con:

```bash
python3 scripts/sync_directory.py
```

El script consulta los archivos públicos `llms.txt` y `sitemap.xml` de los 6 portales (sin dependencias externas) y actualiza `README.md`, `llms.txt`, `portales/*.md`, `data/portales.json` y `data/catalogo.csv`.

## Reglas básicas para Pull Requests

- Mantén todas las URLs apuntando a los dominios canónicos `https://<portal>.pages.dev/...`.
- No edites a mano `data/portales.json` ni `data/catalogo.csv` sin reflejar el cambio en `scripts/sync_directory.py`.
- Verifica que el script finaliza sin advertencias de descuadre entre URLs del sitemap y filas del catálogo.
