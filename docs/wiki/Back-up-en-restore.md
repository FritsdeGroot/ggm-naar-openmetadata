# Back-up en restore van OpenMetadata

Deze pagina beschrijft hoe je de database van een OpenMetadata-installatie met de
GGM-lading veilig back-upt en de back-up controleert. Getest met OpenMetadata 2.0.2
(Docker Compose, MySQL) en GGM 2.5.1.

## Let op: gebruik niet de mysqldump uit de MySQL-container

De image `docker.getcollate.io/openmetadata/db:2.0.2` bevat MySQL 8.0.32. De
`mysqldump` uit die versie heeft een bekende fout
([MySQL-bug #110462](https://bugs.mysql.com/bug.php?id=110462)): bij tabellen met
gegenereerde kolommen schrijft hij ongeldige INSERT-statements (`VALUES ,...`).
In OpenMetadata geldt dat onder meer voor `glossary_term_entity`, de tabel met alle
GGM-termen.

Het gevolg: de dump van die tabel loopt uit tot tientallen gigabytes en is daarna
onbruikbaar. In onze test leverde 16 MB aan termen binnen een minuut meer dan 50 GB op.

OpenMetadata vraagt in de
[documentatie](https://docs.open-metadata.org/latest/deployment/backup-restore-metadata)
mysqldump 8.3 of hoger. Gebruik daarom een losse client, bijvoorbeeld de officiële
image `mysql:8.4` (getest met `mysql:8.4.11`). Zet in een vaste back-up altijd een exacte versie vast
(`mysql:8.4.x`), zodat de back-up niet ongemerkt van client wisselt.

Gemeld bij OpenMetadata: [#35194](https://github.com/open-metadata/OpenMetadata/issues/35194)
(mysqldump 8.0.32 in de db-image). De mysqldump in de ingestion-image van 2.0.2 start
niet (`libssl.so.1.1` ontbreekt), zie
[#18909](https://github.com/open-metadata/OpenMetadata/issues/18909).

## Back-up maken

De client draait als tijdelijke container in het Compose-netwerk van OpenMetadata en
schrijft de dump rechtstreeks naar een gekoppelde map.

```bash
NET=openmetadata-docker_app_net      # Compose-netwerk; controleer met: docker network ls
DOEL=/pad/naar/backups               # map voor de dump
DBU=$(docker exec openmetadata_server printenv DB_USER)
umask 077
printf 'MYSQL_PWD=%s\n' "$(docker exec openmetadata_server printenv DB_USER_PASSWORD)" > "$DOEL/.dump.env"
docker run --rm --network "$NET" --env-file "$DOEL/.dump.env" -v "$DOEL":/backup mysql:8.4 \
  mysqldump -h mysql -u"$DBU" --single-transaction --no-tablespaces --triggers \
  --databases openmetadata_db --result-file=/backup/openmetadata_db.sql
rm -f "$DOEL/.dump.env"
tail -1 "$DOEL/openmetadata_db.sql"  # moet eindigen op: -- Dump completed on ...
gzip "$DOEL/openmetadata_db.sql"
```

Toelichting:

- **Databasegebruiker van OpenMetadata.** In de standaardinstallatie mag `root` alleen
  vanuit de MySQL-container zelf inloggen. `openmetadata_user` heeft volledige rechten
  op `openmetadata_db`, en dat is genoeg voor een back-up.
- **Wachtwoord via `--env-file`.** Zo komt het niet in de proceslijst van de host.
- **`--no-tablespaces`.** Daarvoor zou het recht PROCESS nodig zijn, en dat heeft
  `openmetadata_user` niet.
- **`--result-file` in plaats van `> bestand`.** Grote hoeveelheden uitvoer via
  `docker exec` of `docker run` naar de host sturen is traag en belast de
  Docker-daemon zwaar.

Ter indicatie: na een lading van GGM 2.5.1 (947 objecttypen, 4.534 attributen,
1.344 relaties) is de dump ongeveer 570 MB SQL en 57 MB gecomprimeerd. Het maken
duurt minder dan een minuut.

## Back-up controleren

Een back-up is pas betrouwbaar als je hem hebt teruggezet. Dat kan zonder je
installatie te raken, in een tijdelijke container met dezelfde database-image:

```bash
zcat /pad/naar/backups/openmetadata_db.sql.gz > /pad/naar/restore/restore.sql
docker run -d --name restoretest -e MYSQL_ROOT_PASSWORD=test \
  -v /pad/naar/restore:/restore:ro docker.getcollate.io/openmetadata/db:2.0.2
until docker logs restoretest 2>&1 | grep -q 'ready for connections.*port: 3306'; do sleep 3; done
docker exec restoretest sh -c 'mysql -uroot -ptest < /restore/restore.sql'
docker exec restoretest mysql -uroot -ptest -N -e "
  SELECT COUNT(*) FROM openmetadata_db.glossary_term_entity;
  SELECT COUNT(*) FROM openmetadata_db.entity_relationship;"
docker rm -f restoretest
```

Vergelijk de aantallen met je draaiende database. Twee aandachtspunten:

- **Uitpakken op de host.** De database-image heeft geen `zcat`.
- **Wachten op `port: 3306` in het logboek.** Bij de eerste start draait de image
  eerst een tijdelijke server zonder netwerk (`port: 0`). Een controle met
  `SELECT 1` kan op die tijdelijke server al slagen, terwijl hij daarna nog
  herstart.

## Terugzetten in de eigen installatie

Volg hiervoor de
[documentatie van OpenMetadata](https://docs.open-metadata.org/latest/deployment/backup-restore-metadata):
de back-up terugzetten in een nieuwe database en OpenMetadata daarop laten
verwijzen (`OM_DATABASE`). Na het terugzetten moet de zoekindex opnieuw worden
opgebouwd: **Settings → Applications → Search Indexing → Run Now**.

Dit is in dit project nog niet in een eigen installatie getest; de controle hierboven
wel.

## Bekende valkuilen

- **Een afgebroken back-up loopt in de container door.** Stop je een script dat
  `docker exec ... mysqldump` aanroept, dan blijft mysqldump binnen de container actief
  en houdt hij latere back-ups tegen (`Waiting for table flush`). Zoek hem op met
  `SHOW FULL PROCESSLIST` en stop hem met `KILL <id>`.
- **De logboektabellen groeien snel.** Na een volledige lading zijn de tabellen
  van de workflow-engine (`ACT_HI_*`), `successful_sent_change_events`,
  `audit_log_event` en `change_event` samen groter dan de GGM-inhoud zelf. Dat is
  normaal. Gecomprimeerd valt het mee.
