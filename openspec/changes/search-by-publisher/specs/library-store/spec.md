## MODIFIED Requirements

### Requirement: Full-text index tracks the book records

The store SHALL maintain a full-text index over book title, the names of all its authors, series, tags, description, and publisher that reflects the current contents of the book records after every insert, update, and delete.

#### Scenario: New book becomes findable

- **WHEN** a book is saved
- **THEN** a full-text query matching its title returns that book

#### Scenario: Updated book reflects new values

- **WHEN** a book already in the store is saved again with a different title
- **THEN** a full-text query for the new title returns it, and a query for the old title does not

#### Scenario: Deleted book disappears from search

- **WHEN** a book record is deleted
- **THEN** a full-text query matching its former title does not return it

#### Scenario: The publisher is indexed

- **WHEN** a book is saved, or a database from before the publisher was indexed is upgraded
- **THEN** a full-text query for a word of its publisher, limited to the publisher, returns that
  book
