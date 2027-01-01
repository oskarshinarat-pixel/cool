# Gren ga-data – test av GA-dokumentets köp- och säljregler

Den här grenen hämtar data till förregistrering 7 (`forreg/forregistrering_7_dokumentets_regler_aktier.txt`)
och kör testet. Inget körs förrän du själv startar det.

## Så startar du
1. Gå till grenen **ga-data** på GitHub.
2. Välj **Add file → Create new file**, döp filen till `kor.txt`, skriv vad som helst och tryck **Commit changes**.
3. Vänta tills körningen under fliken **Actions** är klar (cirka 15–40 minuter).

## Vad körningen gör
- `scripts/ga_hamta_sec.py` hämtar S&P 500-medlemskap (GitHub, fja05680/sp500) samt rapporttider (8-K punkt 2.02)
  och intäkter (XBRL) från SEC. Det är offentlig data och sparas i `data/`.
- `scripts/ga_backtest.py` hämtar dagliga kurser från Yahoo Finance i minnet, kör reglerna och sparar bara
  månadsavkastning, sammanfattningar och loggar i `results/`. Kurserna sparas inte i repot.

Om SEC skulle neka anropen kan du lägga in en hemlighet med namnet `SEC_USER_AGENT`
(Settings → Secrets and variables → Actions), till exempel `GA-studie dittnamn@example.com`.

## Så gick det till (2027-01-01)
- Körning 1 stoppades: SEC nekade GitHubs servrar (HTTP 403), så ingen kurs hämtades och ingen avkastning räknades.
- SEC-datan hämtades i stället via webbläsaren från samma källor (data.sec.gov) och ligger nu i `data/`:
  `sec_koppling.csv` (kortnamn → CIK), `sec_8k_202.csv` (tidpunkt för varje 8-K punkt 2.02) och
  `sec_intakter.csv` (intäkter, det först inlämnade värdet för varje tagg och period).
  `ga_hamta_sec.py` hoppar därför över SEC-hämtningen när filerna redan finns.
- Hur datan tolkas beskrivs i `forreg/tillagg_7a_genomforande.txt`, skrivet innan någon avkastning räknades.
