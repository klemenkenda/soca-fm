"""Events (plan 10): things that happen at a time and a place, as rows of ``event``.

store          the types (event_types.csv) and the one upsert
earthquakes    ARSO's list and the EMSC catalogue, and which of them are the same quake
lightning      flashes seen by the satellite
accidents      the police files
road           NAP's road events and roadworks, from the stored polls
interventions  the 112 system SPIN: the yearly report and the live list
outages        ENTSO-E outages, read back from the hourly tables
files          which raw file is which kind; one file into the store; backfill

python -m soca_fm.events backfill --kind accidents
"""
