from bitelearner.review import schedule_review

class Conn:
    def execute(self,*args):
        class R:
            def fetchone(self): return (1,0,0)
        return R()
class DB:
    conn=Conn()
    def update_review(self,*args): self.args=args

def test_review_success_increases_interval():
    db=DB(); schedule_review(db,1,True)
    assert db.args[2]==1 and db.args[3]==1

def test_review_failure_resets_and_counts_lapse():
    db=DB(); schedule_review(db,1,False)
    assert db.args[2]==1 and db.args[4]==1
