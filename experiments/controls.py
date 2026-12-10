"""Model-output stress tests kept outside the inference path. References never enter a generator."""
from src.schemas.contracts import LinearConstraint


class Challenge:
    def __init__(self, generator, variant):
        self.generator = generator
        self.variant = variant

    @property
    def tokens(self):
        return self.generator.tokens

    def generate(self, text, feedback, attempt):
        model = self.generator.generate(text, feedback, attempt)
        if self.variant == "transient_drop" and attempt == 1 and model.constraints:
            model.constraints.pop()
        elif self.variant == "persistent_flip" and model.constraints:
            model.constraints[0].rhs += 1
        elif self.variant == "persistent_extra":
            model.constraints.append(LinearConstraint(name="unrequested", coefficients={"late": 1},
                                                       sense="<=", rhs=100, source_sentence=""))
        return model
