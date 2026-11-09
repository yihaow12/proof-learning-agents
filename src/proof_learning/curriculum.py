"""Original supplementary exercises. Reference solutions stay on the server.

These are not transcriptions of textbook exercises or formal Lean proofs.
All integers use d | n iff n = dk for some integer k; gcd is nonnegative.
"""

from dataclasses import dataclass


TOPICS = {
    "divisibility": {
        "label": "Divisibility and linear combinations", "prerequisites": [],
        "lesson": "For integers d,n, d | n means that n = dk for some integer k. To prove a divisibility statement, you can first identify the required integer-multiple relation. Note that d may be 0: 0 divides only 0. For example, 4 | 12 because 12 = 4·3.",
    },
    "gcd": {
        "label": "Greatest common divisor", "prerequisites": ["divisibility"],
        "lesson": "For integers a,b that are not both zero, gcd(a,b) is their greatest positive common divisor. It divides a and b, and also every integer linear combination of a and b. To compare the gcds of two pairs, you can compare their sets of positive common divisors.",
    },
    "bezout": {
        "label": "Bézout's identity", "prerequisites": ["divisibility", "gcd"],
        "lesson": "Bézout's identity: for integers a,b that are not both zero, there are integers x,y such that ax+by = gcd(a,b). In particular, gcd(a,b)=1 if and only if 1 is an integer linear combination of a and b. Every common divisor of a and b also divides this linear combination.",
    },
    "euclid": {
        "label": "Euclid's lemma and applications", "prerequisites": ["divisibility", "gcd", "bezout"],
        "lesson": "Euclid's lemma: if gcd(a,b)=1 and a | bc, then a | c. Prime form: if a prime p divides bc, then p | b or p | c. The prime form does not apply to arbitrary integers; for example, 6 | 2·3, but 6 divides neither 2 nor 3.",
    },
}

CONVENTIONS = "All variables described as integers lie in Z. d | n means n = dk for an integer k, including d = 0. gcd(a,b) is positive when (a,b) is not (0,0). A prime is an integer p > 1 whose only positive divisors are 1 and p."


@dataclass(frozen=True)
class Item:
    id: str
    topic: str
    title: str
    prompt: str
    hints: tuple[str, str, str]
    solution: str
    dimensions: tuple[str, ...] = ("definitions", "proof_construction")

    def public(self) -> dict:
        return {"id": self.id, "topic": self.topic, "title": self.title,
                "prompt": self.prompt, "source": "Project-authored supplementary exercise · Not a textbook exercise",
                "conventions": CONVENTIONS}


ITEMS = [
    Item("div-transitive", "divisibility", "Transitivity of divisibility",
         "Let a, b, c be integers. If a | b and b | c, prove that a | c.",
         ("Start from the definition of divisibility.", "Introduce integers r,s and write b = ar and c = bs.", "Substitute the first equation into the second, and explain why rs is an integer."),
         "Since a | b and b | c, there are integers r,s such that b=ar and c=bs. Thus c=(ar)s=a(rs). As rs is an integer, a | c. This also covers zero values."),
    Item("div-combination", "divisibility", "Common divisors and linear combinations",
         "Let d, a, b be integers. If d | a and d | b, prove that d | (3a - 2b).",
         ("Express both hypotheses using the definition of divisibility.", "Write a=dr and b=ds, where r,s are integers.", "Write 3a-2b as the product of d and an integer."),
         "Write a=dr and b=ds with r,s in Z. Then 3a-2b=d(3r-2s), and 3r-2s is an integer. Hence d | (3a-2b)."),
    Item("div-cancel", "divisibility", "When cancellation is valid",
         "Let a, b, c be integers with c ≠ 0. If ac | bc, prove that a | b. Explain where c ≠ 0 is used.",
         ("First rewrite divisibility as an equation, then consider cancellation.", "There is an integer k such that bc=ack.", "Since c≠0, cancel c in the integer equation bc=ack to obtain b=ak."),
         "There is an integer k with bc=(ac)k. Since c≠0, cancellation in the integers yields b=ak. Thus a | b. The assumption is essential: if c=0, ac | bc always holds, while a | b need not hold (take a=2,b=1)."),
    Item("gcd-shift", "gcd", "Changing the pair, preserving common divisors",
         "Let a, b be integers, not both zero. Prove that gcd(a+b, b) = gcd(a, b).",
         ("Compare the sets of positive common divisors of the two pairs.", "If d divides both a and b, it divides a+b. For the reverse direction, start from d | (a+b) and d | b.", "For the reverse direction, use a=(a+b)-b. The sets of positive common divisors are equal, so their greatest elements are equal."),
         "For any positive d, d | a and d | b imply d | (a+b) and d | b. Conversely, d | (a+b) and d | b imply d | ((a+b)-b)=a. Thus the sets of positive common divisors coincide. Neither pair is (0,0), so their greatest positive common divisors are equal."),
    Item("gcd-neighbors", "gcd", "Consecutive integers",
         "Prove that gcd(n, n+1) = 1 for every integer n, including n = 0 and negative n.",
         ("Consider any positive common divisor.", "A positive common divisor d divides n and n+1, so it divides their difference.", "It must divide 1, and 1 is always a common divisor."),
         "Any positive common divisor d of n and n+1 divides (n+1)-n=1, so d=1. Conversely, 1 divides both numbers. They are never simultaneously zero, hence gcd(n,n+1)=1 for all integers n."),
    Item("gcd-parity", "gcd", "Integers two apart",
         "Determine all integers n for which gcd(n, n+2) = 1. Prove both directions of your answer.",
         ("Every common divisor must divide the difference of the two numbers.", "Every positive common divisor divides 2, so it can only be 1 or 2.", "Consider odd and even n separately, and determine whether 2 divides both n and n+2."),
         "The answer is exactly the odd integers. Any common divisor of n and n+2 divides 2, so the positive gcd is 1 or 2. If n is odd, 2 does not divide n, so the gcd is 1. If n is even, 2 divides both numbers and the gcd is 2, not 1.",
         ("definitions", "proof_construction", "transfer")),
    Item("bezout-square", "bezout", "Coprimality and squares",
         "Let a, b be integers with gcd(a,b)=1. Prove that gcd(a,b²)=1.",
         ("Try to construct an integer linear combination of a and b² that equals 1.", "Take ax+by=1. Consider squaring the equation.", "1=a(ax²+2bxy)+b²y². Use this equation to constrain the common divisors."),
         "Choose integers x,y with ax+by=1. Squaring gives 1=a(ax²+2bxy)+b²y². Every positive common divisor of a and b² therefore divides 1, so gcd(a,b²)=1. The pair cannot be (0,0) because gcd(a,b)=1.",
         ("tool_selection", "proof_construction", "transfer")),
    Item("bezout-product", "bezout", "Two coprimality conditions",
         "Let a, b, c be integers. If gcd(a,b)=1 and gcd(a,c)=1, prove that gcd(a,bc)=1.",
         ("Express each coprimality condition as a linear combination.", "Take ax+by=1 and au+cv=1, then multiply the equations.", "The product can be rearranged as a(axu+xcv+byu)+bc(yv)=1."),
         "Take ax+by=1 and au+cv=1 with integer coefficients. Multiplication gives 1=a(axu+xcv+byu)+bc(yv). Every positive common divisor of a and bc divides 1. Hence gcd(a,bc)=1.",
         ("tool_selection", "proof_construction", "transfer")),
    Item("bezout-characterization", "bezout", "The set of all linear combinations",
         "Let a,b be integers, not both zero, and let d=gcd(a,b). Prove that {ax+by : x,y ∈ Z} = {dk : k ∈ Z}.",
         ("Equality of sets requires both inclusions.", "Since d divides a and b, it divides every element of the left-hand set. For the other direction, use Bézout's identity.", "If au+bv=d, then dk=a(ku)+b(kv), where ku,kv are integers."),
         "Since d | a and d | b, every ax+by is a multiple of d. Conversely, Bézout gives integers u,v with au+bv=d. For any integer k, dk=a(ku)+b(kv), which is on the left. This proves both inclusions.",
         ("definitions", "tool_selection", "proof_construction", "transfer")),
    Item("euclid-lemma", "euclid", "From coprimality to divisibility",
         "Let a,b,c be integers with gcd(a,b)=1 and a | bc. Derive a | c directly from Bézout's identity.",
         ("Multiply Bézout's identity by a suitable number.", "Take ax+by=1 and multiply by c.", "This gives c=acx+bcy, and both terms on the right are divisible by a."),
         "Choose integers x,y with ax+by=1. Multiplying by c gives c=acx+bcy. Both terms on the right are divisible by a: the second because a | bc. Thus a | c.",
         ("tool_selection", "proof_construction")),
    Item("euclid-common-multiple", "euclid", "Products of coprime factors",
         "Let a,b be positive integers with gcd(a,b)=1. If a | n and b | n for an integer n, prove that ab | n.",
         ("First use one divisibility hypothesis to write n as a product.", "Write n=ak. Apply Euclid's lemma using b | ak and gcd(b,a)=1.", "This gives b | k. Write k=bt to obtain n=abt."),
         "Write n=ak with k in Z. Since b | n=ak and gcd(b,a)=1, Euclid's lemma gives b | k. Write k=bt. Then n=abt, so ab | n.",
         ("tool_selection", "proof_construction", "transfer")),
    Item("euclid-prime-square", "euclid", "Prime divisors of squares",
         "Let p be prime and n an integer. If p | n², prove that p | n. Explain why an arbitrary positive integer cannot replace p.",
         ("Use the prime form of Euclid's lemma, then find a counterexample for an arbitrary positive integer.", "View n² as n·n. For a counterexample, find a nonprime that divides a square but does not divide its base.", "The prime form gives p | n or p | n. A counterexample for arbitrary positive integers is 4 | 2² but 4 ∤ 2."),
         "By the prime form of Euclid's lemma applied to n·n, p | n or p | n, so p | n. The statement fails for arbitrary positive divisors: 4 divides 2² but does not divide 2.",
         ("definitions", "tool_selection", "proof_construction", "transfer")),
]

BY_ID = {item.id: item for item in ITEMS}


def validate_scope(scope: list[str]) -> list[str]:
    if not scope or any(s not in TOPICS for s in scope):
        raise ValueError("Select a valid self-reported learning scope.")
    selected = set(scope)
    for topic in selected:
        if not set(TOPICS[topic]["prerequisites"]).issubset(selected):
            raise ValueError("The learning scope must include the prerequisites of each selected topic.")
    return [s for s in TOPICS if s in selected]
