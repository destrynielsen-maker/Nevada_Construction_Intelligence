# Nevada Construction Intelligence

The first collector covers Las Vegas. City of Las Vegas production tract single-family permits with an explicit issue date. City GIS snapshots can repeat a permit ID. Conflicting current-status observations are left out; issuance uses the official issue date. Jobsite addresses use the street fields. Custom homes, nonresidential permits and trade-only work are outside this configuration.

- [Dashboard](https://destrynielsen-maker.github.io/Nevada_Construction_Intelligence/)
- [Permit JSON](https://destrynielsen-maker.github.io/Nevada_Construction_Intelligence/data/permits.json)
- [Permit CSV](https://destrynielsen-maker.github.io/Nevada_Construction_Intelligence/data/permits.csv)
- [Source health](https://destrynielsen-maker.github.io/Nevada_Construction_Intelligence/data/sources.json)
- [Source health CSV](https://destrynielsen-maker.github.io/Nevada_Construction_Intelligence/data/source-health.csv)
- [New construction RSS](https://destrynielsen-maker.github.io/Nevada_Construction_Intelligence/feeds/new-construction.xml)

Read source health for the latest official issue date, last collection attempt, and last successful refresh. The dashboard shows issuer-level coverage. Stable identities use state, issuing jurisdiction, and the official permit number.

Pull requests run read-only source checks. Production runs persist retained data and report collection failures without clearing history.
