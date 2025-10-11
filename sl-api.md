# SL Journey-planner v2 API Documentation

Source: https://www.trafiklab.se/api/our-apis/sl/journey-planner-2/

## Description

With this API, you can get travel proposals from point A to point B within Stockholm County using SL's traffic. Waxholmsbolaget's traffic is also included in SL's journey planner. The API can be used to calculate travel proposals between any combination of positions and/or stops. The API returns travel proposals based on the "best match" for the input.

This API replaces SL Route planner 3.1, which will be shut down June 30th, 2025.

## URL

This API consists of 3 endpoints, each with their own URL.

```
https://journeyplanner.integration.sl.se/v2/system-info
```

```
https://journeyplanner.integration.sl.se/v2/stop-finder?name_sf=odenplan&any_obj_filter_sf=2&type_sf=any
```

```
https://journeyplanner.integration.sl.se/v2/trips?type_origin=any&type_destination=any&name_origin=9091001000009182&name_destination=9091001000009192&calc_number_of_trips=3
```

## Format

This API returns data in the JSON format.

## Request

### API Keys

This API does not require the use of an API key. You should however not make excessive requests, to ensure the availability and performance of the API for everyone.

If you need large amounts of data, for example to analyze travel times between all stops, GTFS Regional might be better suited for your application.

### Parameters

#### Stop Lookup

| Name                 | Description                                                                                                                                                                                                                                                    |
| -------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| name_sf             | The street or stop name to search for. Name of the locality (e.g. stop name, POI, address) or coordinate. Syntax for coordinates: "<x>:<y>:WGS84[dd.ddddd]" E.g. "18.013809:59.335104:WGS84[dd.ddddd]". Note: Type must be stated in parameter "type_sf". |
| type_sf             | The search . coord for coordinates, or any for street and stop names                                                                                                                                                                                           |
| any_obj_filter_sf | What to search for. Bitmask used in combination with any in type_sf.2 = stops12 = streets and addresses32 = POI46 = all above                                                                                                                                 |

#### Trip search

For a complete list of all parameters, see the OpenAPI specification on the bottom of this page.

| Name                    | Required                     | Description                                                                                                                                                                                                                                                                                                                            |
| ----------------------- | ---------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| type_origin            | Yes                    ...(60967 chars omitted)...            "parent": {
1380                  "id": "placeID:33001080:1",
1381                  "name": "Stockholm",
1382                  "type": "locality"
1383                },
1384                "properties": {
1385                  "stopId": "18001511"
1386                },
1387                "coord": [
1388                  59.31488,
1389                  18.073439
1390                ],
1391                "niveau": 0
1392              },
1393              "productClasses": [
1394                2
1395              ],
1396              "properties": {
1397                "AREA_NIVEAU_DIVA": "0",
1398                "area": "1",
1399                "platform": "1",
1400                "zone": "tfs:33",
1401                "stoppingPointPlanned": "1",
1402                "platformName": "1"
1403              },
1404              "departureTimePlanned": "2025-04-04T10:58:00Z",
1405              "departureTimeEstimated": "2025-04-04T10:58:00Z",
1406              "arrivalTimePlanned": "2025-04-04T10:58:00Z",
1407              "arrivalTimeEstimated": "2025-04-04T10:57:12Z"
1408            },
1409            {
1410              "isGlobalId": true,
1411              "id": "9025001000001011",
1412              "name": "Slussen, Stockholm",
1413              "disassembledName": "1",
1414              "type": "platform",
1415              "coord": [
1416                59.319633,
1417                18.072226
1418              ],
1419              "niveau": 0,
1420              "parent": {
1421                "isGlobalId": true,
1422                "id": "9021001001011000",
1423                "name": "Slussen, Stockholm",
1424                "disassembledName": "Slussen",
1425                "type": "stop",
1426                "parent": {
1427                  "id": "placeID:33001080:1",
1428                  "name": "Stockholm",
1429                  "type": "locality"
1430                },
1433                "coord": [
1434                  59.319533,
1435                  18.071615
1436                ],
1437                "niveau": 0
1438              },
1439              "productClasses": [
1440                2
1441              ],
1442              "properties": {
1443                "AREA_NIVEAU_DIVA": "0",
1444                "area": "1",
1445                "platform": "1",
1446                "zone": "tfs:33",
1447                "stoppingPointPlanned": "1",
1448                "platformName": "1"
1449              },
1450              "arrivalTimePlanned": "2025-04-04T10:59:30Z",
1451              "arrivalTimeEstimated": "2025-04-04T10:58:24Z"
1452            }
1453          ],
1454          "properties": {
1455            "tripId": "9015001001812228"
1456          },
1457          "coords": [
1458            [
1459              59.257695,
1460              18.082629
1461            ],
1462            [
1463              59.257793,
1464              18.082575
1465            ],
1466            [
1467              59.257866,
1468              18.082539
1469            ],
1470            [
1471              59.319331,
1472              18.072437
1473            ],
1474            [
1475              59.319413,
1476              18.072386
1477            ],
1478            [
1479              59.319501,
1480              18.072324
1481            ],
1482            [
1483              59.319621,
1484              18.072231
1485            ]
1486          ],
1487          "realtimeStatus": [
1488            "MONITORED"
1489          ],
1490          "isRealtimeControlled": true
1491        }
1492      ],
1493      "fare": {
1494        "tickets": [
1495          {
1496            "id": "VUX",
1497            "name": "SL enkelbiljett",
1498            "comment": "minutes (xsd:duration)",
1499            "currency": "SEK",
1500            "priceBrutto": 40.57,
1501            "priceNetto": 43,
1502            "taxPercent": 6,
1503            "fromLeg": 0,
1504            "toLeg": 0,
1505            "net": "SL-tarif",
1506            "person": "ADULT",
1507            "travellerClass": "SECOND",
1508            "timeValidity": "SINGLE",
1509            "validMinutes": 75,
1510            "isShortHaul": "NO",
1511            "returnsAllowed": "NO",
1512            "validForOneJourneyOnly": "UNKNOWN",
1513            "validForOneOperatorOnly": "UNKNOWN",
1514            "numberOfChanges": 0,
1515            "validFrom": "2025-04-04T10:42:00Z",
1516            "validTo": "2025-04-04T11:57:00Z",
1517            "validityExtent": "BOARDING",
1518            "properties": {
1519              "priceTotalFare": "0.00",
1520              "riderCategoryName": "Adult",
1521              "tariffProductDefault": [
1521
1522              ],
1523              "tariffProductOption": [
1524
1525              ],
1526              "validityPeriodType": "DURATION"
1527            }
1528          },
1529          {
1530            "id": "RAB",
1531            "name": "SL enkelbiljett",
1532            "comment": "minutes (xsd:duration)",
1533            "currency": "SEK",
1534            "priceBrutto": 24.53,
1535            "priceNetto": 26,
1536            "taxPercent": 6,
1537            "fromLeg": 0,
1538            "toLeg": 0,
1539            "net": "SL-tarif",
1540            "person": "REDUCED",
1541            "travellerClass": "SECOND",
1542            "timeValidity": "SINGLE",
1543            "validMinutes": 75,
1544            "isShortHaul": "NO",
1545            "returnsAllowed": "NO",
1546            "validForOneJourneyOnly": "UNKNOWN",
1547            "validForOneOperatorOnly": "UNKNOWN",
1548            "numberOfChanges": 0,
1549            "validFrom": "2025-04-04T10:42:00Z",
1550            "validTo": "2025-04-04T11:57:00Z",
1551            "validityExtent": "BOARDING",
1552            "properties": {
1553              "priceTotalFare": "0.00",
1554              "riderCategoryName": "Adult",
1555              "tariffProductDefault": [
1556
1557              ],
1558              "tariffProductOption": [
1559
1560              ],
1561              "validityPeriodType": "DURATION"
1562            }
1563          }
1564        ],
1565        "priceCompilations": [
1566          {
1567            "ticketId": "VUX",
1568            "name": "SL enkelbiljett",
1569            "NumberOfTickets": 1,
1570            "priceBrutto": 40.57,
1571            "priceNetto": 43,
1572            "unitPriceBrutto": 40.57,
1573            "unitPriceNetto": 43,
1574            "taxPercent": 6
1575          },
1576          {
1577            "ticketId": "RAB",
1578            "name": "SL enkelbiljett",
1579            "NumberOfTickets": 1,
1580            "priceBrutto": 24.53,
1581            "priceNetto": 26,
1582            "unitPriceBrutto": 24.53,
1583            "unitPriceNetto": 26,
1584            "taxPercent": 6
1585          }
1586        ],
1587        "priceInformations": [
1588          {
1589            "ID": "Default_1",
1590            "Name": "1",
1591            "Content": "Biljettpriset är beräknat på resan i förslaget. För vissa resor går det inte att visa ett pris.",
1592            "URL": "https://sl.se/prisinformation",
1593            "UrlDescription": "Läs mer på sl.se om hur reseplaneraren och uträkningen av biljettpriset funkar.",
1594            "Description": "Friskrivning, gäller både tider och priser "
1595          },
1596          {
1597            "ID": "VUX",
1598            "Name": "SL enkelbiljett"
1599          }
1600        ]
1601      },
1602      "daysOfService": {
1603        "rvb": "000000000000000000000000000000080000000000000000"
1604      }
1605    }
1606  ]
1607}
```

## OpenAPI specification

---

#### About this page

This page was published at May 12, 2025 and last modified at May 13, 2025 .

#### Is there something wrong with this page?

Report an issue| View this page on Github |Edit this page on Github
