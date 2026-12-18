BEGIN;

ALTER TABLE public.skill_aliases
    DROP CONSTRAINT skill_aliases_match_type_ck;

ALTER TABLE public.skill_aliases
    ADD CONSTRAINT skill_aliases_match_type_ck
    CHECK (match_type IN ('whole_word', 'go_language', 'network_context'));

CREATE TEMP TABLE networking_skill_alias_seed (
    skill_name VARCHAR(100) NOT NULL,
    alias VARCHAR(100) NOT NULL,
    match_type VARCHAR(30) NOT NULL
) ON COMMIT DROP;

INSERT INTO networking_skill_alias_seed (skill_name, alias, match_type)
VALUES
    ('Networking', 'networking', 'network_context'),
    ('Networking', 'networking equipment', 'whole_word'),
    ('Networking', 'network infrastructure', 'whole_word'),
    ('Networking', 'network administration', 'whole_word'),
    ('Networking', 'network troubleshooting', 'whole_word'),
    ('Networking', 'computer networking', 'whole_word'),
    ('Network Switches', 'network switch', 'whole_word'),
    ('Network Switches', 'network switches', 'whole_word'),
    ('Network Switches', 'switch', 'network_context'),
    ('Network Switches', 'switches', 'network_context'),
    ('Routers', 'router', 'whole_word'),
    ('Routers', 'routers', 'whole_word'),
    ('Firewalls', 'firewall', 'whole_word'),
    ('Firewalls', 'firewalls', 'whole_word');

INSERT INTO public.skills (name)
SELECT DISTINCT skill_name
FROM networking_skill_alias_seed
ON CONFLICT (name) DO NOTHING;

INSERT INTO public.skill_aliases (skill_id, alias, match_type)
SELECT s.skill_id, seed.alias, seed.match_type
FROM networking_skill_alias_seed seed
JOIN public.skills s ON s.name = seed.skill_name
ON CONFLICT (skill_id, alias) DO UPDATE
SET match_type = EXCLUDED.match_type;

COMMIT;
