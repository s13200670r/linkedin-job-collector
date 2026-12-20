import pytest

from job_analyzer.linkedin import extract_salary

GENUINE = [
    ("📍 Hybrid in Barcelona · 💶 €40K - €60K Gross annual salary range", "€40K - €60K"),
    ("The base pay range for this role is 33.550 EUR to 38.600 EUR annually with additional cash "
     "compensation opportunities in the form of annual cash incentive bonuses.", "33.550 EUR to 38.600 EUR annually"),
    ("Salary: €33,550 - €38,600 gross per year", "€33,550 - €38,600 gross per year"),
    ("Internship stipend of €2,000/month for 6 months", "€2,000/month"),
    ("We pay £45k per annum plus benefits", "£45k per annum"),
    ("SANT QUIRZE Minimum annual salary: €36.000 Variable Pay: 8% of the base", "€36.000"),
    ("For Italy Milan: starting from 52 700 Euros gross per year", "52 700 Euros gross per year"),
    ("Salary: 45\u00a0000 € per year", "45\u00a0000 € per year"),
    ("Salary: €2,500 per month, 2 1234 office days", "€2,500 per month"),
    ("📍 Hybrid in Barcelona · 💶 €40K - €60K Gross annual salary range · ⚡ Flexible hours", "€40K - €60K"),
    ("challenging technical work and continuous learning.\n\n- Salary: €40,000 – 60,000 gross per year.",
     "€40,000 – 60,000 gross per year"),
]

NOT_SALARY = [
    "We've reached unicorn status with a $150M Series D, accelerating our vision",
    "more than 2 million clients, with more than €60 billion in assets under management",
    "That's why we offer: €1,200 per year for your professional training and development",
    "operational fraud prevention across identity fraud, account takeovers, and fraudulent payment activity",
    "Cybersecurity Infrastructure & Security Operations Manager | €64K - €78K Joppy Greater Barcelona",
    "Referral bonuses: up to €6,000 per candidate and €5,000 per client.",
    "YOUR LIFE AT UBISOFT BARCELONA MOBILE (and PERKS) Ticket Restaurant: 220€ per month, "
    "and a flexible compensation plan",
]


@pytest.mark.parametrize(("text", "expected"), GENUINE)
def test_extracts_salary(text, expected):
    assert extract_salary(text) == expected


@pytest.mark.parametrize("text", NOT_SALARY)
def test_ignores_non_salary_amounts(text):
    assert extract_salary(text) is None


def test_empty_description():
    assert extract_salary("") is None
