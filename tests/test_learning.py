from bitelearner.learning import grade_answer, build_session

class FakeDB:
    def due_questions(self): return [q(1),q(2)]
    def weak_questions(self): return [q(3)]
    def new_questions(self, focus): return [q(4),q(5)]

def q(i): return {"id":i,"prompt":str(i)}

def test_exact_answer():
    assert grade_answer({"kind":"short","answer":"A process"},"A process")

def test_empty_answer_wrong():
    assert not grade_answer({"kind":"short","answer":"A process"},"")

def test_mcq_exact():
    assert grade_answer({"kind":"mcq","answer":"B"},"B")
    assert not grade_answer({"kind":"mcq","answer":"B"},"A")

def test_session_interleaves_categories():
    deck=build_session(FakeDB(),"All subjects",5)
    assert [x["id"] for x in deck]==[1,3,4,2,5]
