import requests
from datetime import datetime, timedelta
from urllib.parse import quote_plus
import concurrent.futures

def obter_codigo_ibge(nome_municipio, uf):
    if not nome_municipio or not uf:
        return ""
    try:
        url = f"https://servicodados.ibge.gov.br/api/v1/localidades/estados/{uf}/municipios"
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        municipios = response.json()
        for m in municipios:
            if m["nome"].lower() == nome_municipio.lower():
                return str(m["id"])
    except Exception as e:
        print(f"Erro ao buscar IBGE: {e}")
    return ""

def extrair_partes_controle(numero_controle):
    if not numero_controle:
        return None, None, None
    try:
        partes = numero_controle.split('-')
        if len(partes) < 3:
            return None, None, None
        cnpj = partes[0]
        resto = partes[2]
        seq_ano = resto.split('/')
        if len(seq_ano) != 2:
            return None, None, None
        sequencial = seq_ano[0].lstrip('0') 
        ano = seq_ano[1]
        return cnpj, ano, sequencial
    except Exception:
        return None, None, None

def verificar_itens_edital(numero_controle, termo_busca):
    cnpj, ano, sequencial = extrair_partes_controle(numero_controle)
    if not cnpj or not ano or not sequencial:
        return False
        
    url = f"https://pncp.gov.br/api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{sequencial}/itens"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/json"
    }

    try:
        response = requests.get(url, headers=headers, timeout=10)
        if response.status_code == 200:
            dados = response.json()
            itens = dados if isinstance(dados, list) else dados.get("data", [])
            texto_completo = str(itens).lower()
            if termo_busca.lower() in texto_completo:
                return True
    except Exception:
        pass
    return False

def buscar_licitacoes_pncp(filtros):
    termo_busca = filtros.get("termo", "").strip().lower()
    categoria = filtros.get("categoria", "")
    apenas_me_epp = filtros.get("me_epp") == "on"
    busca_detalhada = filtros.get("busca_detalhada") == "on"
    
    data_inicial = filtros.get("data_inicial", "").replace("-", "")
    data_final = filtros.get("data_final", "").replace("-", "")
    
    if not data_inicial or not data_final:
        data_fim = datetime.now()
        data_inicio = data_fim - timedelta(days=30)
        data_inicial = data_inicio.strftime("%Y%m%d")
        data_final = data_fim.strftime("%Y%m%d")

    palavras_categorias = {
        "aquisicao": ["aquisição", "aquisicao", "compra", "fornecimento"],
        "servico": ["serviço", "servico", "prestação", "prestacao", "contratação de empresa"],
        "credenciamento": ["credenciamento"],
        "obras": ["obra", "engenharia", "reforma", "construção", "construcao"]
    }

    sinonimos = {
        "cadeira": ["cadeira", "assento", "mobiliário", "movel"],
        "mesa": ["mesa", "mobiliário", "movel", "escrivaninha"],
        "computador": ["computador", "desktop", "notebook", "informática", "hardware"],
        "papel": ["papel", "sulfite", "papelaria", "expediente"],
        "limpeza": ["limpeza", "higiene", "detergente", "saneante", "material de limpeza"],
        "carro": ["carro", "veículo", "automóvel", "locação de veículos", "transporte"]
    }

    url = "https://pncp.gov.br/api/consulta/v1/contratacoes/proposta"
    
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/json"
    }

    resultados = []
    
    codigo_ibge = ""
    if filtros.get("municipio") and filtros.get("uf"):
        codigo_ibge = obter_codigo_ibge(filtros["municipio"], filtros["uf"])

    val_min = float(filtros.get("valor_min") or 0.0)
    val_max = float(filtros.get("valor_max") or 0.0)

    termos_para_buscar = [termo_busca]
    if termo_busca:
        for chave, lista_sinonimos in sinonimos.items():
            if termo_busca in chave:
                termos_para_buscar.extend(lista_sinonimos)
                break

    for pagina in range(1, 2):
        params = {
            "dataInicial": data_inicial,
            "dataFinal": data_final,
            "pagina": pagina,
            "tamanhoPagina": 50
        }
        
        if filtros.get("modalidade"):
            params["codigoModalidadeContratacao"] = filtros["modalidade"]
        if filtros.get("uf"):
            params["uf"] = filtros["uf"]
        if codigo_ibge:
            params["codigoMunicipioIbge"] = codigo_ibge
        if apenas_me_epp:
            params["excluirMeEpp"] = "false" 

        try:
            response = requests.get(url, params=params, headers=headers, timeout=15)
            if response.status_code != 200:
                break
                
            dados = response.json()
            itens = dados.get("data", [])
            if not itens:
                break

            editais_para_checar = []

            for item in itens:
                objeto = item.get("objetoCompra", "")
                objeto_lower = objeto.lower()
                
                match_resumo = False
                if termo_busca:
                    for t in termos_para_buscar:
                        if t in objeto_lower:
                            match_resumo = True
                            break
                
                # Se não achou no resumo e a busca detalhada está ligada, manda para a fila
                if termo_busca and not match_resumo and busca_detalhada:
                    editais_para_checar.append(item)
                    continue 
                elif termo_busca and not match_resumo and not busca_detalhada:
                    continue # Pula se não achou e a detalhada está desligada

                if categoria and categoria in palavras_categorias:
                    match_categoria = False
                    for palavra in palavras_categorias[categoria]:
                        if palavra in objeto_lower:
                            match_categoria = True
                            break
                    if not match_categoria:
                        continue

                valor_bruto = item.get("valorTotalEstimado", 0.0) or 0.0
                if val_min > 0 and valor_bruto < val_min:
                    continue
                if val_max > 0 and valor_bruto > val_max:
                    continue

                if valor_bruto == 0.0:
                    valor_formatado = "Sigiloso / Não informado"
                else:
                    valor_formatado = f"R$ {valor_bruto:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
                
                numero_controle = item.get("numeroControlePNCP", "")
                cnpj, ano, sequencial = extrair_partes_controle(numero_controle)
                
                link_pncp = f"https://pncp.gov.br/app/editais/{cnpj}/{ano}/{sequencial}" if cnpj else "#"
                orgao = item.get("orgaoEntidade", {}).get("razaoSocial", "")
                link_google = f"https://www.google.com/search?q={quote_plus(f'{numero_controle} OR edital {orgao}')}"

                resultados.append({
                    "id": numero_controle,
                    "orgao": orgao or "Órgão não informado",
                    "objeto": objeto,
                    "uf": item.get("unidadeOrgao", {}).get("ufSigla", ""),
                    "municipio": item.get("unidadeOrgao", {}).get("municipioNome", ""),
                    "valor": valor_formatado,
                    "link_edital": link_pncp,
                    "link_google": link_google
                })

            # Busca profunda (apenas se o checkbox estiver marcado)
            if busca_detalhada and termo_busca and editais_para_checar:
                # Aumentei o limite para 20 editais
                editais_para_checar = editais_para_checar[:20] 
                with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
                    futuros = {executor.submit(verificar_itens_edital, item.get("numeroControlePNCP"), termo_busca): item for item in editais_para_checar}
                    
                    for futuro in concurrent.futures.as_completed(futuros):
                        item = futuros[futuro]
                        try:
                            encontrou_nos_itens = futuro.result()
                            if encontrou_nos_itens:
                                valor_bruto = item.get("valorTotalEstimado", 0.0) or 0.0
                                valor_formatado = f"R$ {valor_bruto:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") if valor_bruto > 0 else "Sigiloso / Não informado"
                                
                                numero_controle = item.get("numeroControlePNCP", "")
                                cnpj, ano, sequencial = extrair_partes_controle(numero_controle)
                                link_pncp = f"https://pncp.gov.br/app/editais/{cnpj}/{ano}/{sequencial}"
                                orgao = item.get("orgaoEntidade", {}).get("razaoSocial", "")
                                link_google = f"https://www.google.com/search?q={quote_plus(f'{numero_controle} OR edital {orgao}')}"

                                resultados.append({
                                    "id": numero_controle,
                                    "orgao": orgao,
                                    "objeto": item.get("objetoCompra", "") + " (Encontrado nos Itens)",
                                    "uf": item.get("unidadeOrgao", {}).get("ufSigla", ""),
                                    "municipio": item.get("unidadeOrgao", {}).get("municipioNome", ""),
                                    "valor": valor_formatado,
                                    "link_edital": link_pncp,
                                    "link_google": link_google
                                })
                        except Exception:
                            pass

        except Exception as e:
            print(f"Erro na busca principal: {e}")
            break

    return resultados
