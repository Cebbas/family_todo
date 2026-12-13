# Family Todo – Home Assistant custom integration

Skapar riktiga att-göra-listor i Home Assistant:

- varje lista är en riktig `todo.*`-entitet – syns i HA:s inbyggda
  todo-kort, går att bocka av/lägga till uppgifter i via röstassistenten
  (Assist), och fungerar med appar/automationer som redan pratar med
  HA:s todo-plattform
- skapa/döp om/ta bort listor direkt i sidopanelen, utan att gå via
  Inställningar → Enheter & tjänster för varje ny lista
- varje uppgift kan ha en **tilldelad person** (fritext, eller valfri
  `person.*`-entitet från en rullgardin) och en egen **checklista med
  delsteg** – praktiskt för uppgifter som "Städa vardagsrummet" (dammsug,
  dammtorka, dammsug soffan) där du vill bocka av delar av jobbet, inte
  bara hela uppgiften på en gång
- gruppera uppgifter i **sektioner** inom en lista – valfritt kopplade
  till en av dina Home Assistant-**areor** (rum), t.ex. en "Städning"-lista
  med en sektion per rum. Sektioner utan area-koppling funkar också, för
  grupperingar som inte är rumsbaserade (t.ex. "Den här veckan")
- markera en uppgift som **återkommande** (t.ex. "byt sängkläder var
  14:e dag") – att bocka av den lämnar den inte som klar, utan flyttar
  fram förfallodatumet till nästa tillfälle och öppnar den igen automatiskt,
  oavsett om avbockningen skedde i panelen, HA:s eget todo-kort eller via
  röstassistenten
- sätt en **tid** (inte bara datum) på en uppgifts förfallodatum och få en
  **mobilpush-påminnelse** skickad till den tilldelade personen om
  uppgiften fortfarande inte är avbockad när tiden är inne – se
  "Påminnelser" nedan
- välj **listtyp** när du skapar en lista: en vanlig **Att göra**-lista
  (allt ovan) eller en **Inköpslista** – samma sorts `todo.*`-entitet
  under huven, men panelen hoppar över förfallodatum, tilldelning,
  återkommande och delsteg för den, så lägg-till/bocka-av-flödet blir
  snabbare när du står i butiken. Sektioner funkar fortfarande, praktiskt
  som hylla-/butiksgruppering. Byt typ i efterhand genom att döpa om/
  redigera listan i panelen. Inköpslistor har ett eget **Antal**-fält per
  vara och kan få **förvalda butikskategorier** – se "Inköpslistor" nedan
- se **veckans sysslor per person** i panelens **Veckan**-flik, tvärs över
  alla att-göra-listor, och bocka av dem direkt där
- **dra och släpp** uppgifter (även till en annan sektion) och sektioner
  för att ändra ordning – funkar med touch i HA-appen också
- **filtrera** en lista på tilldelad person och **sortera** på
  förfallodatum, tilldelad eller namn

## Känd begränsning: delsteg och tilldelning syns bara i panelen

Home Assistants inbyggda `todo`-plattform har inget begrepp för delsteg
eller tilldelad person – ett todo-item har bara titel, status (klar/inte
klar), beskrivning och förfallodatum. Den begränsningen finns i HA själv,
inte något Family Todo kan runda.

Samma begränsning gäller sektioner (se nedan) – de är inte heller ett
begrepp i HA:s `todo`-schema.

Family Todo löser det genom att lagra delsteg, tilldelning och sektion
som egen utökningsdata vid sidan av, kopplad till uppgiftens id. Det
betyder:

- **I sidopanelen**: full funktionalitet – lägg till/bocka av delsteg,
  välj tilldelad person, se hur många delsteg som är klara.
- **I HA:s eget todo-kort och i röstassistenten**: bara själva
  uppgiftstexten och avbockad/inte avbockad syns, som vilken todo-lista
  som helst. Delstegen och tilldelningen är osynliga där.

Vill du se hur många delsteg som är klara utan att öppna panelen, lägg
till listans todo-entitet på en dashboard – panelen visar en liten
"2/5"-badge per uppgift, kortet gör det inte (se IDEAS.md för en möjlig
lösning: skriva in en sammanfattning i uppgiftens `description`-fält).

## Installation

**Manuellt:**
1. Kopiera mappen `custom_components/family_todo/` till
   `config/custom_components/` på din HA-installation.
2. Starta om Home Assistant.
3. Inställningar → Enheter & tjänster → Lägg till integration → sök på
   **"Family Todo"** och skapa din första lista (du kan skapa fler direkt
   i sidopanelen efteråt).

**Via Marketplace (tidigare HACS):**
1. Öppna **Marketplace** i sidomenyn → **Add from link** (länkikonen på
   mobil)
2. Klistra in `https://github.com/Cebbas/family_todo`, välj typ
   *Integration* och tryck **Add** (första gången ber Marketplace dig
   koppla ett GitHub-konto, det krävs för egna repositories)
3. Installera "Family Todo", starta om HA och lägg sedan till
   integrationen som i steg 3 ovan.

Kör du fortfarande den fristående HACS-integrationen funkar det likadant:
HACS → tre punkter uppe till höger → *Anpassade repositories*.

## Skapa och hantera listor

Efter installation dyker **Att göra** upp som en egen flik i sidomenyn
(inget adminkonto krävs). Där kan du:

- Skapa nya listor (flik "Ny lista") – varje lista blir direkt en
  `todo.*`-entitet, ingen omväg via Inställningar behövs
- Döpa om eller ta bort en lista
- Lägga till, bocka av, redigera och ta bort uppgifter
- Klicka på en uppgift för att öppna delstegs- och tilldelningsvyn

Vill du hellre skapa en lista via **Inställningar → Enheter & tjänster →
Lägg till integration → Family Todo** går det också – funkar precis
likadant, panelens "Ny lista"-flik är bara en genväg.

## Uppgifter

Varje uppgift har:

- **Titel** – texten som visas
- **Status** – klar/inte klar (bocka i via kryssrutan)
- **Beskrivning** och **förfallodatum** – valfria, redigerbara via HA:s
  vanliga todo-gränssnitt (röstassistent, todo-kortet, eller panelen)
- **Tilldelad person** – valfritt, fritext eller vald från en lista med
  `person.*`-entiteter på din HA-instans (panelen)
- **Delsteg** – valfri checklista, en rad per delsteg med egen
  avbockningsstatus (panelen)
- **Sektion** – valfri gruppering inom listan (panelen), se nedan
- **Återkommande** – valfritt upprepningsintervall (panelen), se nedan

## Återkommande uppgifter

Till skillnad från delsteg/tilldelning/sektion är återkommande uppgifter
**inte** bara en panel-grej – de ändrar hur uppgiften faktiskt beter sig
överallt, eftersom Family Todo lyssnar på samma avbockningsanrop oavsett
varifrån det kommer.

Slå på **"Återkommande"** i uppgiftens delstegs-/tilldelningsvy (klicka på
uppgiften), välj ett intervall (t.ex. "2" + "veckor" för "varannan vecka",
eller "1" + "dagar" för varje dag) och spara. Så fort uppgiften bockas av –
i panelen, i HA:s eget todo-kort, eller genom att säga "checka av byta
sängkläder" till röstassistenten – händer detta automatiskt istället för
att den bara blir kvar som avklarad:

1. Uppgiften öppnas igen (status tillbaka till "att göra")
2. Förfallodatumet flyttas fram med intervallet, räknat från föregående
   förfallodatum (eller från idag om inget fanns). Ett **klockslag** följer
   med till nästa tillfälle (så påminnelsen fortsätter att fungera varje
   gång), och tillfällen som redan passerat hoppas över - en veckosyssla
   som bockas av tre veckor sent hamnar på nästa kommande tillfälle i samma
   rytm, inte på ett datum som redan är försenat
3. Eventuella delsteg nollställs, så nästa omgång börjar med en tom
   checklista

Varje sådan avbockning sparas i uppgiftens **Historik** (i redigeringsvyn):
när den gjordes, av vem och om det var i tid eller hur många dagar sent.
Samma sak gäller återkommande delsteg.

Återkommande uppgifter som har mer än 20 % av intervallet kvar till nästa
förfallodatum flyttas till en hopfälld grupp **Kommande** längst ner i sin
sektion, så att det som är aktuellt nu syns först. En veckouppgift hamnar
alltså där tills ungefär 1,4 dagar återstår.

Att bocka **ur** en redan avklarad uppgift (ångra) rullar inte vidare –
bara den faktiska övergången till "klar" gör det. Stäng av "Återkommande"
igen för att göra uppgiften till en vanlig engångsuppgift.

## Påminnelser

**Exempel – "Vattna granen varje dag kl 20":** skapa uppgiften, klicka på
den, sätt **Förfaller** till idag med tiden **20:00**, slå på
**Återkommande** var **1 dag** och tilldela den till dig själv. Har du
kopplat din telefon under **Notiser** får du en push kl 20 varje kväll.
Trycker du **Klar** i notisen (eller bockar av i panelen/kortet) flyttas
den till nästa kväll.

Sätter du bara ett **datum** på en uppgifts förfallodag är det precis som
innan – ingen påminnelse skickas, det syns bara i panelen och på HA:s eget
todo-kort. Lägger du dessutom till en **tid** (klicka på uppgiften → fältet
"Förfaller") kan Family Todo skicka en **mobilpush** till den tilldelade
personen om uppgiften fortfarande inte är avbockad när den tiden är inne –
en gång per tillfälle. En **återkommande** uppgift som inte bockats av
påminns igen vid nästa tillfälle, så "Vattna granen", varje dag kl 20:00,
påminner varje kväll tills den är gjord (ingen extra tjat samma kväll).
Notisen har tre knappar (i HA:s mobilapp):

- **Klar** – bockar av uppgiften direkt från telefonen. En återkommande
  uppgift rullar vidare till nästa tillfälle precis som vid avbockning i
  panelen.
- **Snooza 30 min** – påminner igen om en halvtimme.
- **Hoppa över** (bara återkommande uppgifter) – flyttar till nästa
  tillfälle utan att räknas som gjord i historiken.

Har du redan bockat av uppgiften före klockslaget kommer ingen notis den
dagen: uppgiften har då redan flyttats till nästa tillfälle.

**Bild i notisen:** under **Bild i notisen** i uppgiftens redigeringsvy kan
du ladda upp en bild eller klistra in en `https://`- eller `/local/`-länk.
Bilden visas i push-notisen.

Två saker krävs för att det ska funka:

1. **Uppgiften har en tid på förfallodatumet** – bara datum ger ingen
   påminnelse, det finns inget klockslag att skicka den vid.
2. **Den tilldelade personen har en notistjänst kopplad** – under fliken
   **Notiser** i panelen väljer du, per `person.*`-entitet, vilken
   `notify.*`-tjänst (t.ex. `mobile_app_sebastians_iphone`, från HA:s
   Mobilapp-integration) påminnelsen ska gå till. Mappningen är global
   (gäller alla listor) och sparas separat från själva listorna.

Saknas någon av delarna skickas ingen push – panelen visar en 🔔 (väntar)
respektive ✅🔔 (skickad) bredvid förfallotiden så du ser om en uppgift
faktiskt är på väg att påminnas om, och en varning loggas en gång om
tilldelningen saknar en notiskoppling.

En bakgrundskoll körs var 60:e sekund och letar efter förfallna,
oavbockade uppgifter – ingen extra automation eller inställning i HA:s
`automation`-integration behövs.

## Sektioner

En sektion är en namngiven gruppering av uppgifter inom en lista, t.ex.
ett rum. Skapa en under fliken **"Ny sektion"** längst ner i listkortet:

- **Kopplad till en area**: välj ett rum ur rullgardinen (hämtas från
  Home Assistants egna areor, Inställningar → Områden & zoner) –
  sektionens namn föreslås automatiskt från arean, och den visas med
  areans ikon om den har en
- **Utan area-koppling**: lämna rullgardinen på "Ingen area" och skriv
  vilket namn som helst, t.ex. "Den här veckan" eller "Inför resan" – för
  grupperingar som inte handlar om ett rum

Nya uppgifter läggs till i en vald sektion direkt via rullgardinen bredvid
"Lägg till"-fältet, och en befintlig uppgift kan flyttas mellan sektioner
(eller till "Ingen sektion") i uppgiftens delstegs-/tilldelningsvy. Har
listan inga sektioner än visas uppgifterna som en enkel platt lista, precis
som innan sektioner fanns.

Tar du bort en sektion tas bara grupperingen bort – uppgifterna i den
finns kvar, bara omärkta ("Utan sektion").

Ordningen ändras med dra-och-släpp: ta tag i handtaget (⋮⋮) till vänster
om en uppgift och släpp den på en annan uppgift (före/efter), eller på en
sektion för att lägga den sist där. Sektioner flyttas på samma sätt via
handtaget i sektionsrubriken. Uppgifter går bara att dra när listan visas
i "Egen ordning" (se **Sortera** ovanför uppgifterna).

## Inköpslistor

- **Antal**: skriv mängden i det lilla Antal-fältet bredvid "Ny vara"
  (fritext, t.ex. "2" eller "500 g"), eller ändra den senare genom att
  klicka på varan.
- **Butikskategorier**: knappen **"Lägg till butikskategorier"** skapar
  sektionerna Frukt & grönt, Bröd, Mejeri, Kött & fisk, Frys, Skafferi,
  Dryck, Hushåll och Hygien (de som redan finns hoppas över). Därefter
  sorteras nya varor in automatiskt utifrån nyckelord ("lättmjölk" →
  Mejeri), även när de läggs till via röstassistenten eller HA:s eget
  todo-kort. Välj en sektion eller "Ingen sektion" i rullgardinen för att
  gå förbi gissningen. Kategorierna är vanliga sektioner och går att döpa
  om, flytta och ta bort som vilka andra som helst.

## Veckan

Fliken **Veckan** visar alla oavbockade uppgifter från dina att-göra-
listor som förfaller den valda veckan, grupperade per tilldelad person
(sist "Ej tilldelade"). Delsteg med eget förfallodatum visas som egna
rader. För innevarande vecka tas även försenade uppgifter med (i rött).
Bläddra med pilarna, bocka av direkt i vyn, eller klicka på listnamnet för
att hoppa till uppgiften i sin lista.

## Om en lista inte går att läsa in

Om en listas sparade data är delvis trasig (t.ex. efter en manuell
redigering i `.storage/`) visas det som går att läsa, och ett ärende
dyker upp under **Inställningar → Reparationer**. Originaldatan sparas
oförändrad i `.storage/family_todo_list_<id>.backup_<tidpunkt>`.

## Tester

Modell-/entitetslogik (listmodell, sektioner, CRUD, ordning,
delstegs-räkning) täcks av en pytest-svit under `tests/`, byggd på
`pytest-homeassistant-custom-component`. Köra lokalt:

```bash
pip install -r requirements_test.txt
pytest tests/ -q
```

Körs även automatiskt i CI (`.github/workflows/validate.yml`) vid varje
push/PR.

## Bygga vidare

Se `IDEAS.md` för en avbockningsbar lista över vad som är gjort och vad
som återstår – bland annat sysslor/chores med tilldelning och rotation,
som medvetet lämnats utanför den här första versionen.

## Filstruktur

```
custom_components/
  family_todo/
    __init__.py      # setup, registrerar panel + ws-api, städar lagring vid borttag
    todo.py             # todo.*-entiteten per lista (CRUD, ordning)
    store.py               # ren datamodell (TodoListData/TodoItemData/Section/Subtask/Recurrence) + HA-lagring
    categories.py          # förvalda butikskategorier + nyckelordsgissning för inköpslistor
    agenda.py              # tvärs-över-listor-översikt för Veckan-fliken
    config_flow.py            # skapa ny lista (formulär, eller direkt från panelen)
    panel.py                     # registrerar sidopanelen + statiska filer
    ws_api.py                       # websocket-kommandon som panelen använder
    notify_map.py                      # global person -> notify.*-tjänst-mappning (Notiser-tabben)
    reminders.py                          # periodisk koll som skickar förfallo-påminnelser
    diagnostics.py                        # diagnostikexport per lista
    const.py
    manifest.json
    strings.json
    translations/
      en.json
      sv.json
    www/
      family-todo-panel.js  # sidopanelens UI (vanilla JS)
tests/               # pytest-svit (modell, entitet, ws-api)
hacs.json            # måste ligga i repo-roten, inte under custom_components/ - Marketplace (fd. HACS) kräver den för att installera
requirements_test.txt
pytest.ini
```
