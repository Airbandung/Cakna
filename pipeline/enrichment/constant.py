ROLE_RULES = {
    "Cybersecurity": [
        "security engineer",
        "cybersecurity",
        "information security",
        "soc analyst",
    ],
    "DevOps Engineer": [
        "devops",
        "devops engineer",
        "cloud engineer",
        "cloud administrator",
        "site reliability",
        "sre",
    ],
    "Data Engineer": [
        "data engineer",
        "data engineering",
        "etl developer",
        "etl engineer",
        "data pipeline",
        "big data engineer",
        "analytics engineer",
    ],
    "Data Scientist": [
        "data scientist",
        "machine learning engineer",
        "machine learning scientist",
        "ml engineer",
        "ai engineer",
    ],
    "Network Engineer": [
        "network engineer",
        "network administrator",
    ],
    "System Engineer": [
        "system engineer",
        "systems engineer",
    ],
    "System Administrator": [
        "system administrator",
        "systems administrator",
    ],
    "IT Project Manager": [
        "it project manager",
        "it program manager",
    ],
    "IT Operations": [
        "it executive",
        "it manager",
        "it specialist",
        "it technician",
        "it assistant",
        "it administrator",
        "it engineer",
        "it officer",
        "it internship",
        "it consultant",
    ],
    "Backend Developer": [
        "backend developer",
        "back end developer",
        "back-end developer",
        "api developer",
        "server developer",
        "server-side developer",
    ],
    "Frontend Developer": [
        "front end developer",
        "front-end developer",
        "front end web designer",
        "front-end web designer",
        "frontend developer",
        "react developer",
        "javascript developer",
    ],
    "UX/UI Designer": [
        "ux/ui designer",
        "ui/ux designer",
    ],
    "QA Engineer": [
        "qa engineer",
        "qa analyst",
        "qa tester",
        "quality assurance engineer",
        "software quality assurance",
        "software tester",
        "test engineer",
    ],
    "Data Analyst": [
        "data analyst",
        "bi analyst",
        "business intelligence analyst",
        "reporting analyst",
        "analytics analyst",
    ],
    "Technical Product Manager": [
        "product manager",
    ],
    "Technical Product Owner": [
        "technical product owner",
    ],
    "Software Architect": [
        "software architect",
    ],
    "Software Application Specialist": [
        "software application specialist",
    ],
    "Technical Lead": [
        "technical lead",
    ],
    "Technology Business Analyst": [
        "business analyst",
    ],
    "Business Analyst": [
        "business analyst",
    ],
    "System Analyst": [
        "system analyst",
        "systems analyst",
        "business system analyst",
        "business systems analyst",
    ],
    "Database Administrator": [
        "database administrator",
        "database admin",
        "oracle dba",
    ],
    "Database Engineer": [
        "database engineer",
        "database developer",
    ],
    "Software Engineer": [
        "software engineer",
        "software developer",
        "software development engineer",
        "java developer",
        "javascript developer",
        "web developer",
        "mobile developer",
        "mobile app developer",
        "android developer",
        "ios developer",
        "php developer",
        "salesforce developer",
        "as400 developer",
        "game developer",
        "software consultant",
        ".net developer",
        "rpa developer",
        "senior developer",
        "application developer",
        "programmer",
        "system developer",
        "full stack developer",
        "full-stack developer",
    ],
    "IT Support": [
        "it support",
        "technical support",
        "helpdesk",
        "service desk",
        "application support",
        "software support",
        "system support",
    ],
}

ROLE_EXCLUSIONS = {
    "System Engineer": [
        "quality system engineer",
        "quality systems engineer",
    ],
    "Technical Product Manager": [
        "technical marketing",
    ],
    "Technical Lead": [
        "foundry",
    ],
}

ROLE_CONTEXT_REQUIRED = {
    "Technical Product Manager": [
        "technical",
        "software",
        "digital",
        "technology",
        "it",
    ],
    "Technical Lead": [
        "software",
        "api",
        "development",
        "dynamics",
        ".net",
        "web",
        "front-end",
        "frontend",
        "cloud",
        "data",
        "system",
        "systems",
        "information technology",
        "it",
    ],
    "Technology Business Analyst": [
        "it",
        "information technology",
        "technology",
        "software",
        "system",
        "systems",
        "sap",
        "salesforce",
        "erp",
    ],
}

TECH_ROLE_NAMES = (
    "Cybersecurity",
    "DevOps Engineer",
    "Data Engineer",
    "Data Scientist",
    "Network Engineer",
    "System Engineer",
    "System Administrator",
    "IT Project Manager",
    "IT Operations",
    "Technical Product Manager",
    "Technical Product Owner",
    "Software Architect",
    "Software Application Specialist",
    "Technical Lead",
    "Technology Business Analyst",
    "Backend Developer",
    "Frontend Developer",
    "UX/UI Designer",
    "QA Engineer",
    "Data Analyst",
    "System Analyst",
    "Database Administrator",
    "Database Engineer",
    "Software Engineer",
    "IT Support",
)

SKILL_ALIASES = {

    # Programming
    "python": "Python",
    "java": "Java",
    "javascript": "JavaScript",
    "typescript": "TypeScript",
    "scala": "Scala",
    "golang": "Go",
    "rust": "Rust",

    # Database
    "sql": "SQL",
    "mysql": "MySQL",
    "postgresql": "PostgreSQL",
    "postgres": "PostgreSQL",
    "mongodb": "MongoDB",
    "oracle": "Oracle",

    # Data Engineering
    "etl": "ETL",
    "elt": "ELT",
    "data pipeline": "Data Pipeline",
    "data warehouse": "Data Warehouse",
    "data lake": "Data Lake",
    "spark": "Apache Spark",
    "hadoop": "Hadoop",
    "kafka": "Kafka",
    "airflow": "Apache Airflow",
    "dbt": "dbt",

    # Cloud
    "aws": "AWS",
    "azure": "Azure",
    "gcp": "Google Cloud",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "terraform": "Terraform",

    # Analytics
    "pandas": "Pandas",
    "numpy": "NumPy",
    "excel": "Excel",
    "tableau": "Tableau",
    "power bi": "Power BI",

    # ML
    "tensorflow": "TensorFlow",
    "pytorch": "PyTorch",
    "scikit-learn": "Scikit-Learn",
    "matlab": "MATLAB",
}

BENEFIT_HEADERS = [
    "perks and benefits",
    "employee benefits",
    "what we offer",
    "working for you",
    "benefits",
]

BENEFIT_MAPPING = {

    "Medical": {
        "category": "Health",
        "keywords": [
            "medical",
            "medical coverage",
            "medical insurance",
            "healthcare",
            "health plan",
            "outpatient"
        ]
    },

    "Dental": {
        "category": "Health",
        "keywords": [
            "dental"
        ]
    },

    "Vision": {
        "category": "Health",
        "keywords": [
            "vision"
        ]
    },

    "Insurance": {
        "category": "Health",
        "keywords": [
            "insurance",
            "life insurance",
            "group insurance",
            "employee insurance"
        ]
    },

    "Bonus": {
        "category": "Financial",
        "keywords": [
            "bonus",
            "performance bonus"
        ]
    },

    "Salary Increment": {
        "category": "Financial",
        "keywords": [
            "salary increment",
            "salary review",
            "merit increment"
        ]
    },

    "Career Development": {
        "category": "Development",
        "keywords": [
            "career advancement",
            "learning",
            "growth",
            "education support",
            "training"
        ]
    },

    "Work-Life Balance": {
        "category": "Lifestyle",
        "keywords": [
            "work life balance",
            "work-life balance"
        ]
    },

    "Parking": {
        "category": "Financial",
        "keywords": [
            "parking",
            "parking subsidy"
        ]
    },

    "Meal Allowance": {
        "category": "Financial",
        "keywords": [
            "meal",
            "meal subsidy",
            "subsidised meals"
        ]
    },

    "Employee Discount": {
        "category": "Lifestyle",
        "keywords": [
            "staff discount",
            "food discount",
            "employee privilege"
        ]
    }

}