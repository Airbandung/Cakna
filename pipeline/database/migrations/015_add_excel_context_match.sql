BEGIN;

ALTER TABLE public.skill_aliases
    DROP CONSTRAINT IF EXISTS skill_aliases_match_type_ck;

ALTER TABLE public.skill_aliases
    ADD CONSTRAINT skill_aliases_match_type_ck
        CHECK (
            match_type IN (
                'whole_word',
                'go_language',
                'network_context',
                'excel_context'
            )
        );

UPDATE public.skill_aliases
SET match_type = 'excel_context'
WHERE LOWER(alias) = 'excel';

COMMIT;
