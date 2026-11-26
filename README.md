# getAir Local (Home Assistant, HACS)

Lokalno upravljanje getAir SmartControl prezračevanja brez oblaka. Uporablja ImagineOn "Flake" protokol
prek TLS na vratih TCP 9987 (obratni inženiring uradne aplikacije). Avtentikacija ni potrebna.

## Podprto
- Senzorji: temperatura, vlažnost, tlak, čas delovanja, ure od zamenjave filtra
- Ventilator (po conah): hitrost 0-100 % (4 stopnje)
- Ventilator z odstotki hitrosti in prednastavljenimi načini (Normal, Inverse, Heat Recovery, Night, Boost, Inverse Boost, Boost with Heat Recovery, Auto); izklop = ročni način s hitrostjo 0
- Push posodobitve (brez poizvedovanja), samodejna ponovna povezava

**Branje je preverjeno na pravi napravi (SmartControl Hub 2, fw 1.1.1). Pisanje (hitrost, način) je
eksperimentalno, dokler ga ne potrdite z `getair_probe.py --write-test`.**

## Namestitev prek HACS (Custom repository)
1. HACS → tri pike zgoraj desno → *Custom repositories*.
2. Vnesite URL `https://github.com/janzmazek/getair_local`, kategorija *Integration*.
3. Poiščite "getAir Local" v HACS in kliknite *Download*.
4. Znova zaženite Home Assistant.
5. Nastavitve → Naprave in storitve → Dodaj integracijo → "getAir Local" → vnesite IP (npr. 192.168.1.50), vrata 9987.
6. V usmerjevalniku napravi dodelite fiksen IP (DHCP rezervacija).

## Ročna namestitev
Kopirajte mapo `custom_components/getair_local` v `config/custom_components/` in nadaljujte od 4. korake zgoraj.

Naprava dovoljuje le eno do nekaj hkratnih povezav; če aplikacija ne dobi povezave, jo poskusite znova.

## Licenca
[MIT](LICENSE)
