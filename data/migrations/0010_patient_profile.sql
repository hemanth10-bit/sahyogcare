-- Patient profile (self-service, from the patient portal). phone and dob already exist on patient.
-- address and the emergency contact are optional and only the patient edits them. The front desk is
-- shown the phone on every card and the emergency contact on emergency cards only; never the address or
-- date of birth (ADR-19). Values are validated and normalised by the API, not trusted from the browser.
alter table patient
    add column if not exists address                 text check (char_length(address) <= 300),
    add column if not exists emergency_contact_name  text check (char_length(emergency_contact_name) <= 100),
    add column if not exists emergency_contact_phone text check (char_length(emergency_contact_phone) <= 20);
