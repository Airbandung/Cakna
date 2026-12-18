BEGIN;

CREATE TABLE IF NOT EXISTS public.role_catalog (
    role_id BIGINT PRIMARY KEY REFERENCES public.job_roles(role_id) ON DELETE CASCADE,
    priority INTEGER NOT NULL UNIQUE,
    is_tech BOOLEAN NOT NULL,
    includes TEXT[] NOT NULL CHECK (cardinality(includes) > 0),
    excludes TEXT[] NOT NULL DEFAULT '{}',
    contexts TEXT[] NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS public.benefit_catalog (
    benefit_id BIGINT PRIMARY KEY REFERENCES public.benefits(benefit_id) ON DELETE CASCADE,
    keywords TEXT[] NOT NULL CHECK (cardinality(keywords) > 0)
);

CREATE TABLE IF NOT EXISTS public.benefit_headers (
    header TEXT PRIMARY KEY CHECK (BTRIM(header) <> '')
);

CREATE TABLE IF NOT EXISTS public.requirement_patterns (
    requirement_type VARCHAR(20) NOT NULL CHECK (requirement_type IN ('language', 'education')),
    requirement_value VARCHAR(100) NOT NULL,
    pattern TEXT NOT NULL CHECK (BTRIM(pattern) <> ''),
    priority INTEGER NOT NULL,
    is_generic BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (requirement_type, requirement_value, pattern),
    UNIQUE (requirement_type, priority)
);

CREATE TEMP TABLE role_catalog_seed ON COMMIT DROP AS
SELECT * FROM jsonb_to_recordset($catalog$
[
  {
    "name": "Cybersecurity",
    "priority": 1,
    "is_tech": true,
    "includes": [
      "security engineer",
      "cybersecurity",
      "information security",
      "soc analyst"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "DevOps Engineer",
    "priority": 2,
    "is_tech": true,
    "includes": [
      "devops",
      "devops engineer",
      "cloud engineer",
      "cloud administrator",
      "site reliability",
      "sre"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "Data Engineer",
    "priority": 3,
    "is_tech": true,
    "includes": [
      "data engineer",
      "data engineering",
      "etl developer",
      "etl engineer",
      "data pipeline",
      "big data engineer",
      "analytics engineer"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "Data Scientist",
    "priority": 4,
    "is_tech": true,
    "includes": [
      "data scientist",
      "machine learning engineer",
      "machine learning scientist",
      "ml engineer",
      "ai engineer"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "Network Engineer",
    "priority": 5,
    "is_tech": true,
    "includes": [
      "network engineer",
      "network administrator"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "System Engineer",
    "priority": 6,
    "is_tech": true,
    "includes": [
      "system engineer",
      "systems engineer"
    ],
    "excludes": [
      "quality system engineer",
      "quality systems engineer"
    ],
    "contexts": []
  },
  {
    "name": "System Administrator",
    "priority": 7,
    "is_tech": true,
    "includes": [
      "system administrator",
      "systems administrator"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "IT Project Manager",
    "priority": 8,
    "is_tech": true,
    "includes": [
      "it project manager",
      "it program manager"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "IT Operations",
    "priority": 9,
    "is_tech": true,
    "includes": [
      "it executive",
      "it manager",
      "it specialist",
      "it technician",
      "it assistant",
      "it administrator",
      "it engineer",
      "it officer",
      "it internship",
      "it consultant"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "Backend Developer",
    "priority": 10,
    "is_tech": true,
    "includes": [
      "backend developer",
      "back end developer",
      "back-end developer",
      "api developer",
      "server developer",
      "server-side developer"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "Frontend Developer",
    "priority": 11,
    "is_tech": true,
    "includes": [
      "front end developer",
      "front-end developer",
      "front end web designer",
      "front-end web designer",
      "frontend developer",
      "react developer",
      "javascript developer"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "UX/UI Designer",
    "priority": 12,
    "is_tech": true,
    "includes": [
      "ux/ui designer",
      "ui/ux designer"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "QA Engineer",
    "priority": 13,
    "is_tech": true,
    "includes": [
      "qa engineer",
      "qa analyst",
      "qa tester",
      "quality assurance engineer",
      "software quality assurance",
      "software tester",
      "test engineer"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "Data Analyst",
    "priority": 14,
    "is_tech": true,
    "includes": [
      "data analyst",
      "bi analyst",
      "business intelligence analyst",
      "reporting analyst",
      "analytics analyst"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "Technical Product Manager",
    "priority": 15,
    "is_tech": true,
    "includes": [
      "product manager"
    ],
    "excludes": [
      "technical marketing"
    ],
    "contexts": [
      "technical",
      "software",
      "digital",
      "technology",
      "it"
    ]
  },
  {
    "name": "Technical Product Owner",
    "priority": 16,
    "is_tech": true,
    "includes": [
      "technical product owner"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "Software Architect",
    "priority": 17,
    "is_tech": true,
    "includes": [
      "software architect"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "Software Application Specialist",
    "priority": 18,
    "is_tech": true,
    "includes": [
      "software application specialist"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "Technical Lead",
    "priority": 19,
    "is_tech": true,
    "includes": [
      "technical lead"
    ],
    "excludes": [
      "foundry"
    ],
    "contexts": [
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
      "it"
    ]
  },
  {
    "name": "Technology Business Analyst",
    "priority": 20,
    "is_tech": true,
    "includes": [
      "business analyst"
    ],
    "excludes": [],
    "contexts": [
      "it",
      "information technology",
      "technology",
      "software",
      "system",
      "systems",
      "sap",
      "salesforce",
      "erp"
    ]
  },
  {
    "name": "Business Analyst",
    "priority": 21,
    "is_tech": false,
    "includes": [
      "business analyst"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "System Analyst",
    "priority": 22,
    "is_tech": true,
    "includes": [
      "system analyst",
      "systems analyst",
      "business system analyst",
      "business systems analyst"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "Database Administrator",
    "priority": 23,
    "is_tech": true,
    "includes": [
      "database administrator",
      "database admin",
      "oracle dba"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "Database Engineer",
    "priority": 24,
    "is_tech": true,
    "includes": [
      "database engineer",
      "database developer"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "Software Engineer",
    "priority": 25,
    "is_tech": true,
    "includes": [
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
      "full-stack developer"
    ],
    "excludes": [],
    "contexts": []
  },
  {
    "name": "IT Support",
    "priority": 26,
    "is_tech": true,
    "includes": [
      "it support",
      "technical support",
      "helpdesk",
      "service desk",
      "application support",
      "software support",
      "system support"
    ],
    "excludes": [],
    "contexts": []
  }
]
$catalog$::jsonb)
    AS x(name TEXT, priority INTEGER, is_tech BOOLEAN, includes JSONB, excludes JSONB, contexts JSONB);

INSERT INTO public.job_roles(name)
SELECT name FROM role_catalog_seed
ON CONFLICT (name) DO NOTHING;

INSERT INTO public.role_catalog(role_id, priority, is_tech, includes, excludes, contexts)
SELECT r.role_id, seed.priority, seed.is_tech,
       ARRAY(SELECT jsonb_array_elements_text(seed.includes)),
       ARRAY(SELECT jsonb_array_elements_text(seed.excludes)),
       ARRAY(SELECT jsonb_array_elements_text(seed.contexts))
FROM role_catalog_seed seed JOIN public.job_roles r ON r.name = seed.name
ON CONFLICT (role_id) DO NOTHING;

CREATE TEMP TABLE benefit_catalog_seed ON COMMIT DROP AS
SELECT * FROM jsonb_to_recordset($catalog$
[
  {
    "name": "Medical",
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
  {
    "name": "Dental",
    "category": "Health",
    "keywords": [
      "dental"
    ]
  },
  {
    "name": "Vision",
    "category": "Health",
    "keywords": [
      "vision"
    ]
  },
  {
    "name": "Insurance",
    "category": "Health",
    "keywords": [
      "insurance",
      "life insurance",
      "group insurance",
      "employee insurance"
    ]
  },
  {
    "name": "Bonus",
    "category": "Financial",
    "keywords": [
      "bonus",
      "performance bonus"
    ]
  },
  {
    "name": "Salary Increment",
    "category": "Financial",
    "keywords": [
      "salary increment",
      "salary review",
      "merit increment"
    ]
  },
  {
    "name": "Career Development",
    "category": "Development",
    "keywords": [
      "career advancement",
      "learning",
      "growth",
      "education support",
      "training"
    ]
  },
  {
    "name": "Work-Life Balance",
    "category": "Lifestyle",
    "keywords": [
      "work life balance",
      "work-life balance"
    ]
  },
  {
    "name": "Parking",
    "category": "Financial",
    "keywords": [
      "parking",
      "parking subsidy"
    ]
  },
  {
    "name": "Meal Allowance",
    "category": "Financial",
    "keywords": [
      "meal",
      "meal subsidy",
      "subsidised meals"
    ]
  },
  {
    "name": "Employee Discount",
    "category": "Lifestyle",
    "keywords": [
      "staff discount",
      "food discount",
      "employee privilege"
    ]
  }
]
$catalog$::jsonb)
    AS x(name TEXT, category TEXT, keywords JSONB);

INSERT INTO public.benefits(name, category)
SELECT name, category FROM benefit_catalog_seed
ON CONFLICT (name) DO NOTHING;

INSERT INTO public.benefit_catalog(benefit_id, keywords)
SELECT b.benefit_id, ARRAY(SELECT jsonb_array_elements_text(seed.keywords))
FROM benefit_catalog_seed seed JOIN public.benefits b ON b.name = seed.name
ON CONFLICT (benefit_id) DO NOTHING;

INSERT INTO public.benefit_headers(header)
SELECT jsonb_array_elements_text($catalog$
[
  "perks and benefits",
  "employee benefits",
  "what we offer",
  "working for you",
  "benefits"
]
$catalog$::jsonb)
ON CONFLICT (header) DO NOTHING;

INSERT INTO public.requirement_patterns(requirement_type, requirement_value, pattern, priority, is_generic)
SELECT requirement_type, requirement_value, pattern, priority, is_generic
FROM jsonb_to_recordset($catalog$
[
  {
    "requirement_type": "language",
    "requirement_value": "Malay",
    "pattern": "(?<!\\w)bahasa\\ malaysia(?!\\w)",
    "priority": 1,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Malay",
    "pattern": "(?<!\\w)bahasa\\ melayu(?!\\w)",
    "priority": 2,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Indonesian",
    "pattern": "(?<!\\w)indonesian(?!\\w)",
    "priority": 3,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Vietnamese",
    "pattern": "(?<!\\w)vietnamese(?!\\w)",
    "priority": 4,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Cantonese",
    "pattern": "(?<!\\w)cantonese(?!\\w)",
    "priority": 5,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Japanese",
    "pattern": "(?<!\\w)japanese(?!\\w)",
    "priority": 6,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Mandarin",
    "pattern": "(?<!\\w)mandarin(?!\\w)",
    "priority": 7,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Chinese",
    "pattern": "(?<!\\w)chinese(?!\\w)",
    "priority": 8,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "English",
    "pattern": "(?<!\\w)english(?!\\w)",
    "priority": 9,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Hokkien",
    "pattern": "(?<!\\w)hokkien(?!\\w)",
    "priority": 10,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Spanish",
    "pattern": "(?<!\\w)spanish(?!\\w)",
    "priority": 11,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Arabic",
    "pattern": "(?<!\\w)arabic(?!\\w)",
    "priority": 12,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "French",
    "pattern": "(?<!\\w)french(?!\\w)",
    "priority": 13,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "German",
    "pattern": "(?<!\\w)german(?!\\w)",
    "priority": 14,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Korean",
    "pattern": "(?<!\\w)korean(?!\\w)",
    "priority": 15,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Hakka",
    "pattern": "(?<!\\w)hakka(?!\\w)",
    "priority": 16,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Hindi",
    "pattern": "(?<!\\w)hindi(?!\\w)",
    "priority": 17,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Malay",
    "pattern": "(?<!\\w)malay(?!\\w)",
    "priority": 18,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Tamil",
    "pattern": "(?<!\\w)tamil(?!\\w)",
    "priority": 19,
    "is_generic": false
  },
  {
    "requirement_type": "language",
    "requirement_value": "Thai",
    "pattern": "(?<!\\w)thai(?!\\w)",
    "priority": 20,
    "is_generic": false
  },
  {
    "requirement_type": "education",
    "requirement_value": "Doctorate",
    "pattern": "(?<!\\w)(?:ph\\.?\\s*d\\.?|doctorate|doctoral)(?!\\w)",
    "priority": 1,
    "is_generic": false
  },
  {
    "requirement_type": "education",
    "requirement_value": "Master's degree",
    "pattern": "(?<!\\w)masters?(?:['\u2019]s)?(?:\\s+degree)?(?!\\w)",
    "priority": 2,
    "is_generic": false
  },
  {
    "requirement_type": "education",
    "requirement_value": "Bachelor's degree",
    "pattern": "(?<!\\w)bachelors?(?:['\u2019]s)?(?:\\s+degree)?(?!\\w)",
    "priority": 3,
    "is_generic": false
  },
  {
    "requirement_type": "education",
    "requirement_value": "Associate degree",
    "pattern": "(?<!\\w)associate(?:['\u2019]s)?\\s+degree(?!\\w)",
    "priority": 4,
    "is_generic": false
  },
  {
    "requirement_type": "education",
    "requirement_value": "Diploma",
    "pattern": "(?<!\\w)diploma(?!\\w)",
    "priority": 5,
    "is_generic": false
  },
  {
    "requirement_type": "education",
    "requirement_value": "SPM",
    "pattern": "(?<!\\w)spm(?!\\w)",
    "priority": 6,
    "is_generic": false
  },
  {
    "requirement_type": "education",
    "requirement_value": "STPM",
    "pattern": "(?<!\\w)stpm(?!\\w)",
    "priority": 7,
    "is_generic": false
  },
  {
    "requirement_type": "education",
    "requirement_value": "A-level",
    "pattern": "(?<!\\w)a[- ]levels?(?!\\w)",
    "priority": 8,
    "is_generic": false
  },
  {
    "requirement_type": "education",
    "requirement_value": "Degree",
    "pattern": "(?<!\\w)degree(?!\\s+of)(?!\\w)",
    "priority": 9,
    "is_generic": true
  }
]
$catalog$::jsonb)
    AS x(requirement_type TEXT, requirement_value TEXT, pattern TEXT, priority INTEGER, is_generic BOOLEAN)
ON CONFLICT (requirement_type, requirement_value, pattern) DO NOTHING;

COMMIT;
