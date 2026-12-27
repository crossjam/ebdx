## MODIFIED Requirements

### Requirement: Results identify the file on disk

Each search result SHALL carry the book's title, all of its authors, series, series index, and the absolute path of an EPUB that holds it. A book SHALL appear once in the results, and be counted once, however many locations it has. The path shown SHALL be the first of its locations, in path order, that is not marked as missing, or the first of all if every one is. Table output SHALL say how many other locations there are.

A book whose locations are all marked as missing SHALL still be returned, in its usual place, and table output SHALL mark it as missing. If only some are, table output SHALL say how many. Search SHALL rely on the marks left by indexing and SHALL NOT examine the files itself.

#### Scenario: Path accompanies each hit

- **WHEN** a search returns a book
- **THEN** the result includes the absolute path of an EPUB that holds it

#### Scenario: Books lacking series data still render

- **WHEN** a returned book has no series or series index
- **THEN** the result is displayed with those fields blank rather than failing

#### Scenario: All authors are shown

- **WHEN** a returned book has several authors
- **THEN** the result shows their distinct names in order, separated by commas

#### Scenario: A book with several locations

- **WHEN** a search matches a book that is stored at three paths
- **THEN** it is returned and counted once, and the table shows its first path and that there are two more

#### Scenario: Every file of a book is missing

- **WHEN** a search matches a book whose only location is marked as missing
- **THEN** the book is returned and counted, and the table marks it as missing

#### Scenario: One of several files is missing

- **WHEN** a search matches a book whose first location in path order is marked as missing and
  whose second is not
- **THEN** the path shown is the second, the book is not marked as missing, and the table says
  that one of its other locations is

### Requirement: Search records preserve result fields

Structured search records SHALL include `id`, `title`, `author`, `series`,
`series_index`, the absolute `path`, `description`, `paths`, `missing`, and `missing_paths`. `paths` SHALL list every
location of the book in path order, as an array in JSON formats and as the text of a JSON
array in CSV. `missing_paths` SHALL list those marked as missing in the same way, and `missing`
SHALL be a Boolean that is true only if every location is. Table output SHALL NOT show the
description. Missing series indexes SHALL serialize as JSON
null or an empty CSV cell.

#### Scenario: A result lacks series data

- **WHEN** a matching book has no series index
- **THEN** its structured record preserves that absence without the string `None`

#### Scenario: A result has no description

- **WHEN** a matching book has no description
- **THEN** its structured record holds an empty `description`

#### Scenario: Every location is listed

- **WHEN** a matching book is stored at two paths
- **THEN** its record's `paths` holds both, `path` is the first of them, `missing_paths` is empty,
  and `missing` is false

#### Scenario: Missing files are listed

- **WHEN** a matching book is stored at two paths and the first is marked as missing
- **THEN** its record's `paths` holds both, `path` is the second, `missing_paths` holds the first,
  and `missing` is false
