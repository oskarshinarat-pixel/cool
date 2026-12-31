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
