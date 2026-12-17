# Coleta automática do Pentágono

`pentagono_coleta.py` — coletor reconstruído em dezembro de 2026 para substituir a extração manual que quebrava quando os sites mudavam.

## O que faz
- Coleta os resultados do Resultado Fácil das bancas **Caminho da Sorte**, **Monte Carlos** e **Lotep** (a Tradicional está suspensa por medida provisória e fora da coleta).
- Valida cada extração pelo horário esperado, com tentativas repetidas em caso de falha — nada é gravado pela metade.
- Guarda o histórico em SQLite local (`pentagono.db`).
- Calcula os atrasos dos filtros táticos e detecta alvos no teto de 9x e sequências de 3 repetições do dígito da centena no mesmo prêmio.

## Uso
```sh
python3 pentagono_coleta.py coletar            # ontem + hoje
python3 pentagono_coleta.py backfill --dias 365
python3 pentagono_coleta.py verificar          # coleta + valida + alertas (JSON)
python3 pentagono_coleta.py status
python3 pentagono_coleta.py alertas
```

Somente biblioteca padrão do Python; downloads via `curl`.
