# portafogli-dati

Dati **aggregati** (indici modello vs benchmark e rendita) per i grafici dello
shop di Portafoglio Smart — [shop.portafogliosmart.it](https://shop.portafogliosmart.it).

Un workflow GitHub Actions rigenera `data/pt-data.json` ogni settimana scaricando i
NAV degli ETF da justETF (nessuna API key). Il grafico dello shop legge il file da:

```
https://cdn.jsdelivr.net/gh/portafogliosmartfinance-ui/portafogli-dati@main/data/pt-data.json
```

## Privacy

Questo repository contiene **solo dati aggregati** (serie indicizzate e variazioni %):
gli stessi già visibili pubblicamente nei grafici dello shop. **Non** contiene le
composizioni dei portafogli (ISIN e pesi), che sono il prodotto riservato dello shop.

Le composizioni vengono fornite allo script a runtime tramite il secret
`PT_MODEL_JSON` (Settings → Secrets and variables → Actions) e non sono mai scritte
nel codice né nel file di output.

## Esecuzione manuale

Actions → *Aggiorna dati portafogli* → **Run workflow**.
