BEGIN;

CREATE TEMP TABLE web_skill_alias_seed (
    skill_name VARCHAR(100) NOT NULL,
    alias VARCHAR(100) NOT NULL
) ON COMMIT DROP;

INSERT INTO web_skill_alias_seed (skill_name, alias)
VALUES
    ('PHP', 'php'),
    ('Laravel', 'laravel'),
    ('MVC', 'mvc'),
    ('Routing', 'routing'),
    ('Middleware', 'middleware'),
    ('Blade', 'blade'),
    ('Web Development', 'web development'),
    ('HTML', 'html'),
    ('CSS', 'css'),
    ('AJAX', 'ajax'),
    ('Relational Databases', 'relational databases'),
    ('Relational Databases', 'relational database'),
    ('Database Design', 'database design'),
    ('Optimization', 'optimisation'),
    ('Optimization', 'optimization'),
    ('Querying', 'querying'),
    ('Version Control', 'version control'),
    ('Git', 'git'),
    ('REST API', 'restful api'),
    ('REST API', 'restful apis'),
    ('REST API', 'rest api'),
    ('REST API', 'rest apis'),
    ('Vue.js', 'vue.js'),
    ('Vue.js', 'vuejs'),
    ('Vue.js', 'vue'),
    ('React', 'react'),
    ('React', 'react.js'),
    ('React', 'reactjs');

INSERT INTO public.skills (name)
SELECT DISTINCT skill_name
FROM web_skill_alias_seed
ON CONFLICT (name) DO NOTHING;

INSERT INTO public.skill_aliases (skill_id, alias, match_type)
SELECT s.skill_id, seed.alias, 'whole_word'
FROM web_skill_alias_seed seed
JOIN public.skills s ON s.name = seed.skill_name
ON CONFLICT (skill_id, alias) DO NOTHING;

COMMIT;
