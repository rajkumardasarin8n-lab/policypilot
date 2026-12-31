-- Batch 2 (D65): each document's identity, so answers and citations can name the exact product version.
-- UIN = Unique Identification Number given by IRDAI; its "V03" / "V04" part is the version.
alter table documents add column if not exists uin text;
alter table documents add column if not exists product_code text;