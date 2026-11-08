"""Original supplementary exercises. Reference solutions stay on the server.

These are not transcriptions of textbook exercises or formal Lean proofs.
All integers use d | n iff n = dk for some integer k; gcd is nonnegative.
"""

from dataclasses import dataclass


TOPICS = {
    "divisibility": {
        "label": "整除与线性组合", "prerequisites": [],
        "lesson": "对整数 d,n，d | n 表示存在整数 k 使 n = dk。证明整除结论时，可先说明所需的整数倍关系。注意 d 可以是 0：0 只整除 0。例：4 | 12，因为 12 = 4·3。",
    },
    "gcd": {
        "label": "最大公因数", "prerequisites": ["divisibility"],
        "lesson": "对不同时为 0 的整数 a,b，gcd(a,b) 是它们最大的正公因数。它整除 a 和 b，也整除 a,b 的每一个整数线性组合。比较两组整数的 gcd，可以比较两组的全部正公因数。",
    },
    "bezout": {
        "label": "Bézout 恒等式", "prerequisites": ["divisibility", "gcd"],
        "lesson": "Bézout 恒等式：对不同时为 0 的整数 a,b，存在整数 x,y 使 ax+by = gcd(a,b)。特别地，gcd(a,b)=1 等价于 1 可以写成 a,b 的整数线性组合。共同整除 a,b 的数也整除这个线性组合。",
    },
    "euclid": {
        "label": "Euclid 引理与应用", "prerequisites": ["divisibility", "gcd", "bezout"],
        "lesson": "Euclid 引理：若 gcd(a,b)=1 且 a | bc，则 a | c。素数版本：若素数 p 整除 bc，则 p | b 或 p | c。一般整数不能直接使用素数版本；例如 6 | 2·3，但 6 既不整除 2，也不整除 3。",
    },
}

CONVENTIONS = "All variables described as integers lie in Z. d | n means n = dk for an integer k, including d = 0. gcd(a,b) is positive when (a,b) is not (0,0). A prime is a positive integer greater than 1."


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
                "prompt": self.prompt, "source": "项目自编补充题 · 非教材原题",
                "conventions": CONVENTIONS}


ITEMS = [
    Item("div-transitive", "divisibility", "整除的传递性",
         "Let a, b, c be integers. If a | b and b | c, prove that a | c.",
         ("从整除的定义出发。", "分别引入整数 r,s，写出 b = ar 与 c = bs。", "把第一个等式代入第二个，并说明 rs 是整数。"),
         "Since a | b and b | c, there are integers r,s such that b=ar and c=bs. Thus c=(ar)s=a(rs). As rs is an integer, a | c. This also covers zero values."),
    Item("div-combination", "divisibility", "公因数与线性组合",
         "Let d, a, b be integers. If d | a and d | b, prove that d | (3a - 2b).",
         ("用整除的定义写出两个已知条件。", "设 a=dr，b=ds，其中 r,s 为整数。", "将 3a-2b 写成 d 与一个整数的乘积。"),
         "Write a=dr and b=ds with r,s in Z. Then 3a-2b=d(3r-2s), and 3r-2s is an integer. Hence d | (3a-2b)."),
    Item("div-cancel", "divisibility", "可以消去的条件",
         "Let a, b, c be integers with c ≠ 0. If ac | bc, prove that a | b. Explain where c ≠ 0 is used.",
         ("先把整除改写为等式，再考虑消去。", "存在整数 k 使 bc=ack。", "因为 c≠0，整数等式 bc=ack 可以消去 c，得到 b=ak。"),
         "There is an integer k with bc=(ac)k. Since c≠0, cancellation in the integers yields b=ak. Thus a | b. The assumption is essential: if c=0, ac | bc always holds, while a | b need not hold (take a=2,b=1)."),
    Item("gcd-shift", "gcd", "换一组数，公因数不变",
         "Let a, b be integers, not both zero. Prove that gcd(a+b, b) = gcd(a, b).",
         ("比较两组数的正公因数集合。", "如果 d 同时整除 a,b，它整除 a+b；反向从 d | (a+b) 与 d | b 出发。", "反向利用 a=(a+b)-b。两组正公因数相同，因此最大者相同。"),
         "For any positive d, d | a and d | b imply d | (a+b) and d | b. Conversely, d | (a+b) and d | b imply d | ((a+b)-b)=a. Thus the sets of positive common divisors coincide. Neither pair is (0,0), so their greatest positive common divisors are equal."),
    Item("gcd-neighbors", "gcd", "相邻整数",
         "Prove that gcd(n, n+1) = 1 for every integer n, including n = 0 and negative n.",
         ("考察任意一个正公因数。", "正公因数 d 整除 n 和 n+1，因此整除两者之差。", "它必须整除 1；而 1 总是公因数。"),
         "Any positive common divisor d of n and n+1 divides (n+1)-n=1, so d=1. Conversely, 1 divides both numbers. They are never simultaneously zero, hence gcd(n,n+1)=1 for all integers n."),
    Item("gcd-parity", "gcd", "间隔两个整数",
         "Determine all integers n for which gcd(n, n+2) = 1. Prove both directions of your answer.",
         ("公因数一定整除两数之差。", "任何正公因数整除 2，所以只可能是 1 或 2。", "分别讨论 n 为奇数与偶数，判断 2 是否同时整除 n,n+2。"),
         "The answer is exactly the odd integers. Any common divisor of n and n+2 divides 2, so the positive gcd is 1 or 2. If n is odd, 2 does not divide n, so the gcd is 1. If n is even, 2 divides both numbers and the gcd is 2, not 1.",
         ("definitions", "proof_construction", "transfer")),
    Item("bezout-square", "bezout", "互素与平方",
         "Let a, b be integers with gcd(a,b)=1. Prove that gcd(a,b²)=1.",
         ("尝试构造 a 与 b² 的整数线性组合，结果为 1。", "取 ax+by=1。考虑将等式平方。", "1=a(ax²+2bxy)+b²y²。由这个等式约束公因数。"),
         "Choose integers x,y with ax+by=1. Squaring gives 1=a(ax²+2bxy)+b²y². Every positive common divisor of a and b² therefore divides 1, so gcd(a,b²)=1. The pair cannot be (0,0) because gcd(a,b)=1.",
         ("tool_selection", "proof_construction", "transfer")),
    Item("bezout-product", "bezout", "两个互素条件",
         "Let a, b, c be integers. If gcd(a,b)=1 and gcd(a,c)=1, prove that gcd(a,bc)=1.",
         ("将两个互素条件各写成一个线性组合。", "取 ax+by=1 和 au+cv=1，再将它们相乘。", "乘积可以整理成 a( axu+xcv+byu )+bc(yv)=1。"),
         "Take ax+by=1 and au+cv=1 with integer coefficients. Multiplication gives 1=a(axu+xcv+byu)+bc(yv). Every positive common divisor of a and bc divides 1. Hence gcd(a,bc)=1.",
         ("tool_selection", "proof_construction", "transfer")),
    Item("bezout-characterization", "bezout", "所有线性组合的形状",
         "Let a,b be integers, not both zero, and let d=gcd(a,b). Prove that {ax+by : x,y ∈ Z} = {dk : k ∈ Z}.",
         ("集合相等需要两个包含关系。", "d 整除 a,b，所以整除左边每个元素；另一个方向用 Bézout 恒等式。", "若 au+bv=d，则 dk=a(ku)+b(kv)，其中 ku,kv 为整数。"),
         "Since d | a and d | b, every ax+by is a multiple of d. Conversely, Bézout gives integers u,v with au+bv=d. For any integer k, dk=a(ku)+b(kv), which is on the left. This proves both inclusions.",
         ("definitions", "tool_selection", "proof_construction", "transfer")),
    Item("euclid-lemma", "euclid", "从互素到整除",
         "Let a,b,c be integers with gcd(a,b)=1 and a | bc. Derive a | c directly from Bézout's identity.",
         ("将 Bézout 恒等式乘以一个合适的数。", "取 ax+by=1，并乘以 c。", "得到 c=acx+bcy，右侧两项都被 a 整除。"),
         "Choose integers x,y with ax+by=1. Multiplying by c gives c=acx+bcy. Both terms on the right are divisible by a: the second because a | bc. Thus a | c.",
         ("tool_selection", "proof_construction")),
    Item("euclid-common-multiple", "euclid", "互素因子的乘积",
         "Let a,b be positive integers with gcd(a,b)=1. If a | n and b | n for an integer n, prove that ab | n.",
         ("先利用一个整除条件把 n 写成乘积。", "写 n=ak。由 b | ak 及 gcd(b,a)=1，应用 Euclid 引理。", "得到 b | k；写 k=bt 后，n=abt。"),
         "Write n=ak with k in Z. Since b | n=ak and gcd(b,a)=1, Euclid's lemma gives b | k. Write k=bt. Then n=abt, so ab | n.",
         ("tool_selection", "proof_construction", "transfer")),
    Item("euclid-prime-square", "euclid", "素数与平方的整除",
         "Let p be prime and n an integer. If p | n², prove that p | n. Explain why an arbitrary positive integer cannot replace p.",
         ("使用素数版本的 Euclid 引理；再为一般正整数寻找反例。", "把 n² 看作 n·n。反例可以取一个非素数整除某个平方，但不整除底数。", "素数引理给出 p | n 或 p | n。一般正整数的反例是 4 | 2² 但 4 ∤ 2。"),
         "By the prime form of Euclid's lemma applied to n·n, p | n or p | n, so p | n. The statement fails for arbitrary positive divisors: 4 divides 2² but does not divide 2.",
         ("definitions", "tool_selection", "proof_construction", "transfer")),
]

BY_ID = {item.id: item for item in ITEMS}


def validate_scope(scope: list[str]) -> list[str]:
    if not scope or any(s not in TOPICS for s in scope):
        raise ValueError("请选择有效的已学范围。")
    selected = set(scope)
    for topic in selected:
        if not set(TOPICS[topic]["prerequisites"]).issubset(selected):
            raise ValueError("已学范围需要包含所选主题的前置知识。")
    return [s for s in TOPICS if s in selected]
