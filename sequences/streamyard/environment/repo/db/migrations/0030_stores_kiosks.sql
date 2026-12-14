-- Kiosks installed per store, for the dashboard's device view.
CREATE TABLE store_devices (
    device_id    text PRIMARY KEY,
    store_id     text NOT NULL REFERENCES stores (id),
    device_type  text NOT NULL CHECK (device_type IN ('TILL', 'KIOSK')),
    installed_on date NOT NULL,
    removed_on   date
);
CREATE INDEX store_devices_store_idx ON store_devices (store_id);
