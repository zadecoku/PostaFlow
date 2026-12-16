# PostaFlow | Raporti i punës

**Për pronarin e projektit · 14 dhjetor 2026**

## Përmbledhje për pronarin

PostaFlow u hap me sukses në një mjedis prove. Aplikacioni u shërben disa bizneseve dhe lidh porositë me stokun, dërgesat, kthimet dhe arkëtimet. Pasi siguruam të dhënat e zonës kohore për Windows, **kaluan të 158 testet automatike**.

**Projekti ende nuk është gati për përdorim me të dhëna reale.** Dy pjesë të panelit japin shifra të ndryshme për të ardhurat e konfirmuara. Edhe struktura e bazës së të dhënave ndryshon sipas mënyrës së krijimit.

**Rekomandimi për pronarin.** Të miratohet [faza 8.1](../HANDOVER.md#remediation-roadmap-phase-8) për izolimin e testeve, kontrollin e lidhjeve mes tabelave dhe përputhjen e modeleve me migrimet. Puna për këtë fazë ende nuk ka nisur.

## Çfarë tregoi prova

### Si ndikon transporti te të ardhurat

Për të njëjtat katër porosi të dorëzuara gjatë muajit të provës, paneli shfaqi dy vlera. Të gjitha shifrat në këtë shembull vijnë nga të dhëna demonstrimi.

| Treguesi | Vlera | Çfarë përfshin në këtë shembull |
| --- | ---: | --- |
| Grafiku «Të ardhurat e konfirmuara» dhe treguesi «Të ardhura këtë muaj» | 24 100 lekë | Produktet bashkë me transportin |
| Treguesi «Të ardhura të konfirmuara» dhe shitjet neto në raport | 22 900 lekë | Vetëm produktet |
| Diferenca | **1 200 lekë** | Katër tarifa transporti nga 300 lekë |

[Paneli](../app/dashboard/routes.py) mbledh totalin e porosive për grafikun. [Moduli financiar](../app/financial/service.py) dhe [raporti i shitjeve](../app/reporting_service.py) nisen nga çmimet e artikujve. Për fazën 8.4, pronari duhet të përcaktojë nëse transporti përfshihet në të ardhurat e konfirmuara apo paraqitet veçmas. Deri atëherë, këta tregues nuk duhen përdorur për vendime financiare.

### Baza e të dhënave dhe instalimi

- **Skema.** Të 14 migrimet u zbatuan në një bazë të re SQLite. Versioni i fundit ishte `5e7c9a2b4d18` dhe kontrolli i integritetit dha `ok`. Modelet dhe migrimet përmbanin të njëjtat 44 tabela të aplikacionit. Megjithatë, `flask db check` raportoi dallime në 18 indekse të 11 tabelave. Për shembull, te porositë ndryshojnë indeksimi sipas biznesit dhe ai sipas statusit.
- **Lidhjet mes tabelave.** Në lidhjen e provuar, SQLite nuk i zbatonte automatikisht kufizimet e çelësave të huaj (`PRAGMA foreign_keys = 0`). Baza e sapokrijuar nuk kishte shkelje të këtyre lidhjeve. Shumica e testeve e krijojnë skemën nga modelet me `db.create_all()`, ndërsa instalimi përdor migrimet. Kjo shpjegon pse duhen kontrolluar të dyja mënyrat.
- **Ora lokale.** Në Windows, instalimi vetëm me [paketat e deklaruara](../requirements.txt) nuk mjaftoi për të shfaqur datat sipas orës së Tiranës. Rekomandojmë të përfshihet `tzdata` për Windows dhe të verifikohet instalimi nga e para.

## Si funksionon PostaFlow

1. **Hyrja dhe të drejtat.** Pasi përdoruesi hyn, aplikacioni kontrollon anëtarësinë në biznesin aktiv, rolin, lejet dhe planin e abonimit. Plani cakton kufijtë për porositë mujore, produktet aktive dhe anëtarët e ekipit.
2. **Porosia dhe stoku.** Punonjësi zgjedh klientin dhe produktet. Porosia ruan çmimin dhe koston e secilit artikull në atë çast. Sistemi rezervon sasinë e kërkuar. Stoku i disponueshëm llogaritet duke zbritur sasinë e rezervuar nga stoku fizik.
3. **Dërgesa dhe kthimi.** Kur porosia niset, sistemi zbret sasinë nga stoku. Anulimi para nisjes e liron rezervimin. Një porosi mund të ketë një dërgesë. Për ta rikthyer mallin në stok, punonjësi duhet të konfirmojë marrjen fizike, gjendjen e përshtatshme për rishitje dhe miratimin e kthimit në stok.
4. **Arkëtimi dhe raportimi.** Për pagesat në dorëzim, biznesi krahason shumën e arkëtuar nga korrieri me shumën e transferuar, pasi zbriten komisionet dhe tarifat. Raportet mbulojnë shitjet, kthimet, shpenzimet dhe fitimin e vlerësuar. Aplikacioni nuk kryen fiskalizim.

Këto janë rregullat që synon të zbatojë sistemi. [Auditimi i mëparshëm](../HANDOVER.md#phase-7-audit-summary) dokumenton raste problematike te rezervimet, rimbursimet, rakordimi me korrierët dhe siguria e llogarive. Ai rendit 74 gjetje, prej të cilave 17 me rrezik të lartë. Këto shifra i përkasin auditimit të fazës 7. Në këtë shqyrtim verifikuam vetëm një pjesë të tyre.

## Struktura teknike

| Pjesa | Teknologjitë dhe funksioni |
| --- | --- |
| Aplikacioni | Python 3.14 dhe Flask 3.1.2. [Pika e nisjes](../run.py) thërret [funksionin e krijimit](../app/__init__.py), i cili regjistron 23 module Flask me 151 rrugë, pa përfshirë skedarët statikë. |
| Hyrja dhe lejet | Flask-Login menaxhon sesionet. Flask-WTF mbron formularët. [Kontrollet e biznesit](../app/tenant.py) dhe [rregullat e abonimit](../app/subscriptions/service.py) përcaktojnë veprimet e lejuara. |
| Të dhënat | SQLite në zhvillim, [modelet SQLAlchemy](../app/models.py) dhe [migrimet](../migrations/versions/) me Flask-Migrate dhe Alembic. Skedari lokal i parazgjedhur është `instance/postaflow.db`. |
| Ndërfaqja | Serveri gjeneron faqet në shqip me Jinja. Projekti ka 84 shabllone HTML dhe përdor CSS e JavaScript. Bootstrap 5.3.3, Chart.js 4.4.7, ikonat Lucide dhe fonti Inter ngarkohen nga interneti. |
| Rregullat e punës | [Shërbimi i stokut](../app/inventory_service.py) dhe [shërbimi i statusit të porosisë](../app/order_status_service.py) lidhin shitjen me magazinën. Llogaritjet monetare përdorin `Decimal`. Eksportet mbështesin CSV, Excel me openpyxl dhe PDF me ReportLab. |
| Ekzekutimi | [Docker Compose](../docker-compose.yml) parashikon një shërbim me Gunicorn dhe dy procese pune, në adresën lokale `127.0.0.1:5000`. Testet përdorin pytest dhe pytest-flask. Në projekt nuk ka proces automatik testimi për çdo ndryshim në Git. |

Sipas [dokumentit të dorëzimit](../HANDOVER.md#known-limitations), pagesat e abonimeve dhe ftesat trajtohen manualisht. Integrimet e drejtpërdrejta me korrierët, pagesat dhe postën elektronike mbeten për fazat e mëvonshme. Kopja rezervë e bazës nuk përfshin skedarët e ngarkuar.

## Regjistri i veprimtarive

### 14 dhjetor 2026 · Shqyrtimi fillestar

**Qëllimi.** Të përcaktojmë si funksionon aplikacioni, çfarë nevojitet për ta ekzekutuar dhe cilat çështje kërkojnë vendim përpara zhvillimit të mëtejshëm.

| Veprimtaria | Rezultati |
| --- | --- |
| Kontrolli i gjendjes në Git | Dega `main` nuk kishte ndryshime lokale. Krijuam dhe aktivizuam degën lokale `codex/project-overview` nga versioni `5d17fbe`. |
| Shqyrtimi i dokumentacionit | Krahasuam [udhëzimet e instalimit](../README.md) dhe [dokumentin e dorëzimit](../HANDOVER.md) me kodin. Për gjendjen pas auditimit dhe radhën e punës përdorëm dokumentin e dorëzimit. |
| Përgatitja e provës | Përdorëm një kopje të përkohshme të versionit të shqyrtuar, Python 3.14.3 dhe paketat e deklaruara në projekt. Testet përdorën të dhëna të sajuara. |
| Prova e parë në Windows | Testi i dërgesave dështoi gjatë shfaqjes së datës. Python nuk gjeti zonën `Europe/Tirane`. Për përsëritjen e provës përdorëm të dhënat lokale të paketës `tzdata` 2026.5 përmes `PYTHONTZPATH`, pa ndryshuar projektin. |
| Testet automatike | Fillimisht kaluan 40 teste për porositë, dërgesat dhe të drejtat e përdoruesve. Më pas kaluan të 158 testet në 2 minuta e 50 sekonda. Këtu përfshihen edhe 40 testet e para. |
| Kontrolli i instalimit | Zbatuam të 14 migrimet në një bazë të re prove dhe krahasuam strukturën me modelet. Regjistruam dallimet në indekse dhe gjendjen e kontrollit të çelësave të huaj. |
| Prova e aplikacionit | Faqja kryesore, faqja e hyrjes dhe `/healthz` u përgjigjën me kodin 200. Pa hyrë në llogari, kërkesa për panelin u ridrejtua te faqja e hyrjes. |
| Prova me të dhëna demonstrimi | Krijuam 8 klientë, 8 produkte dhe 30 porosi në kopjen e përkohshme. Pas hyrjes, 13 faqe u përgjigjën me kodin 200. Krahasuam grafikun mujor me treguesit financiarë dhe raportin e shitjeve. |
| Dokumentimi dhe përfundimi | Ruajtëm në degën e punës vetëm këtë regjistër. Përgatitëm veçmas një përmbledhje njëfaqëshe në PDF për pronarin dhe hoqëm mjedisin e përkohshëm të provës. Dega `main`, kodi i aplikacionit dhe të dhënat reale mbetën të pandryshuara. |

**Kufijtë e kontrollit.** Përdorëm klientin e testimit të Flask. Nuk kontrolluam pamjen në shfletues, Docker, PostgreSQL, ngarkesën me shumë përdorues apo shërbime të jashtme. Të gjitha ndryshimet mbetën lokale.

### 14 dhjetor 2026 · Hapja e aplikacionit për provë në shfletues

**Qëllimi.** Të mundësojmë eksplorimin e ndërfaqes në kompjuterin lokal, në degën `codex/project-overview`.

| Veprimtaria | Rezultati |
| --- | --- |
| Përgatitja e mjedisit lokal | Instaluam Python 3.14.3, paketat e projektit dhe `tzdata` për Windows. Verifikuam leximin e zonës `Europe/Tirane`. Konfigurimi dhe mjedisi lokal përjashtohen nga Git. |
| Përgatitja e të dhënave | Zbatuam 14 migrimet në bazën e re `instance/postaflow-demo.db`. Shtuam 8 klientë, 8 produkte dhe 30 porosi fiktive. Aktivizuam `DEMO_MODE` vetëm gjatë krijimit të tyre. |
| Hapja në shfletues | Nisëm serverin vetëm në `127.0.0.1:5000`. Kontrolli `/healthz` dha `ok`. Hymë me llogarinë demonstrative dhe verifikuam që paneli i biznesit «Butiku Elegance» u shfaq në shqip. |

E lamë panelin të hapur për eksplorim. Ndryshimet që bëhen gjatë provës ruhen në bazën lokale të demonstrimit. Në Git përditësuam vetëm këtë regjistër.

### 14 dhjetor 2026 · Organizimi i punës dhe i testimit

Në degën `codex/project-overview` shqyrtuam si i merr paneli të dhënat e porosive, si i llogarit treguesit dhe si i paraqet në ekran. Përdorëm shembullin e tarifave të transportit nga prova e mëparshme për të dalluar një mospërputhje mes raporteve nga një problem në paraqitjen e tyre.

**Roli ynë kryesor në PostaFlow është menaxhimi i projektit dhe testimi.** Për çdo problem do të dokumentojmë hapat për ta riprodhuar, rezultatin e pritur, rezultatin e vërejtur dhe ndikimin te biznesi. Kur një rregull kërkon vendim nga pronari, do ta shënojmë si çështje të hapur. Pas korrigjimit do të përsërisim provën. Në këtë seancë përditësuam vetëm raportin në projekt.

### Si do të vazhdojë regjistri

Për çdo seancë të re do të shtojmë një hyrje me datën, degën dhe objektivin, veprimet e kryera, skedarët e ndryshuar, rezultatet e verifikimit dhe vendimet që mbeten për pronarin. Hyrjet e mëparshme do të ruhen që të mund të ndiqet ecuria e projektit.
