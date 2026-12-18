BEGIN;

CREATE TEMP TABLE programming_skill_alias_seed (
    skill_name VARCHAR(100) NOT NULL,
    alias VARCHAR(100) NOT NULL
) ON COMMIT DROP;

INSERT INTO programming_skill_alias_seed (skill_name, alias)
VALUES
    ('C++', 'c++'),
    ('C#', 'c#'),
    ('.NET', '.net'),
    ('.NET', 'dotnet');

INSERT INTO public.skills (name)
SELECT DISTINCT skill_name
FROM programming_skill_alias_seed
ON CONFLICT (name) DO NOTHING;

INSERT INTO public.skill_aliases (skill_id, alias, match_type)
SELECT s.skill_id, seed.alias, 'whole_word'
FROM programming_skill_alias_seed seed
JOIN public.skills s ON s.name = seed.skill_name
ON CONFLICT (skill_id, alias) DO NOTHING;

COMMIT;
