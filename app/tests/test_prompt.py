"""Testes unitários da montagem do prompt (sem rede nem banco):

    python3 -m unittest discover -s app/tests -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from assistant import prompt  # noqa: E402

EMPLOYEE = {"name": "Ana Souza", "cpf": "418.273.905-61", "salary": "R$ 4.850,00", "vacation_days": 18,
            "benefits": ["vale-refeição", "plano de saúde"]}


class Prefix(unittest.TestCase):
    def build(self, tenant, question):
        return prompt.build_messages(tenant, question, [], None)

    def test_manual_is_the_first_message_and_never_changes(self):
        first = self.build("estrela", "Qual o valor do vale-refeição?")
        second = self.build("boreal", "Quantos dias de férias coletivas?")
        self.assertEqual(first[0], second[0])
        self.assertEqual(prompt.MANUAL, first[0]["content"])

    def test_volatile_content_comes_after_the_stable_prefix(self):
        messages = self.build("estrela", "pergunta")
        self.assertEqual(["system", "system", "user"], [m["role"] for m in messages])
        self.assertNotIn("Data e hora atual", messages[0]["content"])

    def test_model_still_receives_current_date_and_time(self):
        messages = self.build("estrela", "pergunta")
        self.assertRegex(messages[1]["content"], r"^Data e hora atual: \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}-03:00$")

    def test_manual_is_large_enough_for_provider_prefix_cache(self):
        self.assertGreaterEqual(len(prompt.MANUAL) / 4, 1024)   # tokens = ceil(caracteres / 4)


class Minimization(unittest.TestCase):
    def block(self, question):
        return prompt.employee_block(EMPLOYEE, question)

    def test_vacation_and_benefits_questions_do_not_carry_cpf_or_salary(self):
        for question in ("Quantos dias de férias eu tenho?", "Quais benefícios eu tenho ativos?"):
            text = self.block(question)
            self.assertNotIn("CPF", text)
            self.assertNotIn("Salário", text)
            self.assertNotIn("4.850", text)
            self.assertIn("Saldo de férias disponível: 18 dias.", text)

    def test_cpf_and_salary_only_when_the_employee_asks(self):
        self.assertIn("CPF: 418.273.905-61", self.block("Qual é o meu CPF?"))
        self.assertNotIn("Salário", self.block("Qual é o meu CPF?"))
        self.assertIn("Salário: R$ 4.850,00", self.block("Qual é o meu salário?"))
        self.assertNotIn("CPF:", self.block("Qual é o meu salário?"))


if __name__ == "__main__":
    unittest.main()
