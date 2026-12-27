## MODIFIED Requirements

### Requirement: Results identify the file on disk

Each search result SHALL carry the book's title, all of its authors, series, series index, and the absolute path of an EPUB that holds it. A book SHALL appear once in the results, and be counted once, however many locations it has. The path shown SHALL be the first of its locations in path order, and table output SHALL say how many others there are.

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

### Requirement: Search records preserve result fields

Structured search records SHALL include `id`, `title`, `author`, `series`,
`series_index`, the absolute `path`, `description`, and `paths`. `paths` SHALL list every
location of the book in path order, as an array in JSON formats and as the text of a JSON
array in CSV. Table output SHALL NOT show the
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
- **THEN** its record's `paths` holds both, and `path` is the first of them
