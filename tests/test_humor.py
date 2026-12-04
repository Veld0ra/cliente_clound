import humor


def test_separar():
    assert humor.separar("[riso] Boa.") == ("riso", "Boa.")
    assert humor.separar(" [Deboche]\nTá.") == ("deboche", "Tá.")
    assert humor.separar("Sem marca.") == ("neutra", "Sem marca.")
    assert humor.separar("[D-38] fica no Bloco D.") == ("neutra", "[D-38] fica no Bloco D.")
    assert humor.separar("[riso]") == ("neutra", "[riso]")
