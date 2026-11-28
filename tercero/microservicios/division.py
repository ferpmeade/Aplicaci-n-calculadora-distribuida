CODIGO_REQ = "DIV_REQ"
CODIGO_RES = "DIV_RES"
VERSION = "1.0"

def ejecutar(a, b):
    if b == 0:
        return None, "No se puede dividir entre cero"
    return a / b, None