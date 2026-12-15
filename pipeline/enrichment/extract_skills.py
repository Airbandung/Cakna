from database.connection import get_db_connection
from enrichment.skill_extractor import extract_skills_from_text
from utils.logger import get_logger

logger = get_logger(__name__)

def get_or_create_skill(cursor, skill):

    cursor.execute(
        """
        INSERT INTO skills(name)
        VALUES(%s)

        ON CONFLICT(name)
        DO UPDATE SET name = EXCLUDED.name

        RETURNING skill_id
        """,
        (skill,)
    )

    return cursor.fetchone()[0]


def insert_job_skill(cursor, job_id, skill_id):

    cursor.execute(
        """
        INSERT INTO job_skills(
            job_id,
            skill_id,
            skill_type
        )
        VALUES(%s,%s,%s)

        ON CONFLICT(job_id, skill_id)
        DO NOTHING
        """,
        (
            job_id,
            skill_id,
            "technical"
        )
    )


def extract_skills():

    conn = get_db_connection()
    cursor = conn.cursor()


    cursor.execute(
        """
        SELECT j.job_id, j.description, EXISTS (
            SELECT 1
            FROM job_skills js
            JOIN skills s ON s.skill_id = js.skill_id
            WHERE js.job_id = j.job_id
              AND js.skill_type = 'technical'
              AND s.name = 'Go'
        )
        FROM jobs j
        """
    )


    jobs = cursor.fetchall()

    logger.info(f"Processing {len(jobs)} jobs")

    count = 0

    for job_id, description, has_go_skill in jobs:

        skills = extract_skills_from_text(
            description
        )

        if has_go_skill and "Go" not in skills:
            cursor.execute(
                """
                DELETE FROM job_skills js
                USING skills s
                WHERE js.job_id = %s
                  AND js.skill_id = s.skill_id
                  AND js.skill_type = 'technical'
                  AND s.name = 'Go'
                """,
                (job_id,),
            )


        for skill in skills:

            skill_id = get_or_create_skill(
                cursor,
                skill
            )

            insert_job_skill(
                cursor,
                job_id,
                skill_id
            )


        count += 1

        if count % 1000 == 0:
            conn.commit()
    
    conn.commit()
    cursor.close()
    conn.close()
    
    logger.info(f"Skill extraction complete.")

    


if __name__ == "__main__":
    extract_skills()