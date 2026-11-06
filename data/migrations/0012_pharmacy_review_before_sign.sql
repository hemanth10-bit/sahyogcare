-- ADR-20 addendum 2: the doctor sends the medicine lines to the pharmacy while the note is still a draft; the
-- pharmacy confirms or declines each line; the doctor can sign only when every line is confirmed. A line is
-- created when the doctor sends it (not when the note is signed), so it carries its review state.
--   proposed   sent by the doctor, waiting for the pharmacy
--   confirmed  the pharmacy can supply it (it is dispensable only once the note is signed)
--   declined   the pharmacy cannot supply it; the reason is in rx_fulfilment.detail
--   withdrawn  the doctor changed or removed the line after sending it
-- 'pending' is kept for rows written by the first version of the flow (none exist in a fresh database).
alter table prescription drop constraint if exists prescription_status_check;
alter table prescription add constraint prescription_status_check check (status in
    ('pending', 'proposed', 'confirmed', 'declined', 'withdrawn', 'dispensed', 'substituted', 'unavailable', 'superseded'));

alter table rx_fulfilment drop constraint if exists rx_fulfilment_action_check;
alter table rx_fulfilment add constraint rx_fulfilment_action_check check (action in
    ('confirmed', 'declined', 'dispensed', 'substituted', 'unavailable'));
