# Nevada Construction Intelligence

The Las Vegas collector covers production tract single-family permits with an explicit issue date. City GIS snapshots can repeat a permit ID. Conflicting current-status observations are left out; issuance uses the official issue date. Jobsite addresses use the street fields. Custom homes, nonresidential permits and trade-only work are outside this configuration.

Three [City permit histories](https://services1.arcgis.com/F1v0ufATbBQScMtY/arcgis/rest/services/OpenData_Building_Permits_/FeatureServer/0/query?f=pjson&where=APNO%20IN%20%28%27P26-01480%27%2C%27P26-01481%27%2C%27P26-01482%27%29&outFields=APNO%2CAPBLDGKEY%2CPRCLID%2CAPTYPE%2CWORKTYPE%2CISSDTTM%2CSTNO%2CSTNAME%2CSUFFIX%2CSUBDIV&returnGeometry=false) issued September 24, 2026 contain two street numbers per parcel. A December 17 review matched the following City observations to the Clark County Assessor’s **Location Address**. The City remains the issuing authority.

| City permit | Parcel evidence | Prior number | Verified jobsite |
| --- | --- | --- | --- |
| P26-01480 | [125-06-821-053](https://maps.clarkcountynv.gov/assessor/AssessorParcelDetail/parceldetail.aspx?hdnparcel=12506821053&logo=1) | 9265 | 9557 Kent Falls Pl |
| P26-01481 | [125-06-821-054](https://maps.clarkcountynv.gov/assessor/AssessorParcelDetail/parceldetail.aspx?hdnparcel=12506821054&logo=1) | 9261 | 9553 Kent Falls Pl |
| P26-01482 | [125-06-821-055](https://maps.clarkcountynv.gov/assessor/AssessorParcelDetail/parceldetail.aspx?hdnparcel=12506821055&logo=1) | 9257 | 9549 Kent Falls Pl |

Each collection still requires the verified address in the City observations for any of these permits it finds. Only the reviewed address pair on the same application, parcel, legal lot, work class and issue date can be reconciled. Other conflicts fail collection and retain the last good history. The Assessor check is a manual review.

Henderson coverage uses the city's [Open Development Permits residential layer](https://maps.cityofhenderson.com/arcgis/rest/services/public/OpenDevPermits/MapServer/1). It includes active issued detached single-family production and custom permits. The layer can omit closed permits. Issue dates are stored as date-only values at UTC midnight. The City of Henderson is a separate issuer from the City of Las Vegas and Clark County.

Elko County coverage uses the four latest consecutive complete months in the county's [Building & Safety archive](https://www.elkocountynv.net/your_services_2/document_center.php). The collector reconciles every numbered address and issuance row to each PDF's printed total before selecting new detached primary homes and explicitly described primary commercial offices or caregiver residences. Work outside those classes remains outside the feed. Each permit links to its source PDF page. The County issuer is separate from the City of Elko.

Boulder City coverage uses the two latest consecutive reports from the city's [monthly permit archive](https://www.bcnv.org/Archive.aspx?AMID=37). The collector reconciles each report's printed total and selects new detached homes and multifamily buildings with both an issued status and an explicit Date Issued. Each permit links to the official workbook. Source health shows the archive's coverage dates and the date of the latest verified issuance.

Lyon County covers explicit new detached construction and production repeat permits from the county's two latest consecutive [monthly issued registers](https://www.lyon-county.org/639/Building-Permit-Summary). It checks every numbered row and links each published permit to the exact report page. The county reports omit a grand total and some work types are clipped, so the collector leaves unclassified work outside the issued feed. County records remain separate from independent city issuers.

The [Reno planning view](https://destrynielsen-maker.github.io/Nevada_Construction_Intelligence/reno-planning.html) collects City of Reno planning and engineering applications from the public project map. Each case keeps its official submitted date and link. The map is partial. For example, the City newsletters list LDC27-00051 and LDC27-00058 outside the verified map snapshot. Search dates, the latest verified submission, and collection status are available in the [planning JSON](https://destrynielsen-maker.github.io/Nevada_Construction_Intelligence/data/reno-planning.json). City application cases are excluded from issued permit exports and RSS.

- [Dashboard](https://destrynielsen-maker.github.io/Nevada_Construction_Intelligence/)
- [Permit JSON](https://destrynielsen-maker.github.io/Nevada_Construction_Intelligence/data/permits.json)
- [Permit CSV](https://destrynielsen-maker.github.io/Nevada_Construction_Intelligence/data/permits.csv)
- [Source health](https://destrynielsen-maker.github.io/Nevada_Construction_Intelligence/data/sources.json)
- [Source health CSV](https://destrynielsen-maker.github.io/Nevada_Construction_Intelligence/data/source-health.csv)
- [New construction RSS](https://destrynielsen-maker.github.io/Nevada_Construction_Intelligence/feeds/new-construction.xml)

Read source health for the latest official issue date, last collection attempt, and last successful refresh. The dashboard shows issuer-level coverage. Stable identities use state, issuing jurisdiction, and the official permit number.

Pull requests run read-only source checks. Production runs persist retained data and report collection failures without clearing history.

## Carson City planning

The separate Carson City planning export publishes selected reviewed [City meeting documents](https://carsoncity.granicus.com/ViewPublisher.php?view_id=1). Confirmed action dates are present when official records verify a vote. Docket entries carry the published meeting date and their review status. Proposed project sizes and lot counts describe the staff papers.

Update the checked-in `data/carson-city-planning-intake.json` only with official case IDs, dated review, agenda, exact PDF page and document hash. The scheduled workflow republishes the reviewed intake between updates. Reno’s planning collection uses its existing separate source. Carson City’s historical issued archive remains outside the live issued collector.
