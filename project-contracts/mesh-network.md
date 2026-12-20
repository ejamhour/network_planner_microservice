# Mesh network planning

The [advanced Mesh operations contract](mesh-operations.md) specifies step 5.1:
batches, automatic retries, latest-state inspection and separate redesign
proposals. Their implemented SDK surface is documented there; the core workflow
below is only the basic execution sequence. A two-endpoint link project uses this same Mesh workflow; no
separate SDK link-project API is required.

## SDK v2: server-managed project workflow

After opening, synchronizing, building and activating the project:

```python
preparation = project.mesh.add_repeaters(geo_base_url=features_url)
if preparation["valid"]:
    candidates = project.mesh.build_candidate_edges()
    if candidates["valid"]:
        metrics = project.mesh.compute_metrics(geo_base_url=features_url)
        if metrics["valid"] and metrics["complete"]:
            solution = project.mesh.solve()
            if solution["valid"]:
                final = project.mesh.remove_unused_repeaters()
```

Each stage is explicit. Inspect `valid` and `issues` before continuing. Metric
batches and supplied costs use the same call options as Graph/Cell; use
`batch.next_offset` to continue incomplete bounded batches. `get_metrics()` and
`get_solution()` inspect the current Mesh execution. `get_result()` retrieves a
saved Mesh result without activating a worker; `save_result()` is an optional
copy/retrieval convenience. No manual save is required after successful solve or
pruning.

The server reads inputs and resolves Mesh defaults. Metrics evaluate both
directions by default and retain their maximum; explicit `bidirectional=False`
overrides that default. Symmetric-feature assumptions come from the prepared
Mesh settings unless supplied explicitly. Solve defaults to the prepared
`segment_threshold` when `max_edge_metric` is omitted or `None`; a numeric limit
overrides it. Shared SDK calls do not interpret project settings.

Pruning requires a saved current Mesh solution. It removes only unused proposed
repeaters and uses the existing retained-graph solve with the previous solver
options. It does not repeat feature extraction or repeater search, and preserves
original sites, required interfaces and source files. Its result distinguishes
selected, used and removed repeaters; repeating the call reuses matching saved
state.

Producing calls automatically save their complete output inventories locally:

- `outputs/features/` index/chunks for reusable raw measurements;
- `outputs/planning/checkpoint.json` for exact ongoing state;
- effective antenna placement TOML at the output path in the inventory;
- `outputs/mesh_preparation.json`, updated through metrics, solve and pruning
  despite its historical filename;
- `result.json` for the solved/pruned network, including `mesh_network`, expansion
  evidence, original required interfaces and final solution scenario/node data.

The pole inventory remains a separate input; it is not embedded wholesale in the
checkpoint. [Activation and restoration](project-restoration.md) restore partial
metrics, solved or pruned state without rerunning search, pruning or solve.
[Explicit close](project-close.md) verifies saved artifacts before deleting server
storage. These stages have API/SDK regression coverage; full example-notebook
acceptance is separate. Bounded/background expansion and separate link-improvement proposals are
implemented; see the advanced operations contract for their SDK methods.

## Original SDK compatibility reference

The sections below describe the preserved original SDK, its endpoint names and
artifact layout. They are not the SDK v2 call/delivery contract above.

O `MeshPlanner` coordena a inclusão progressiva de repetidores usando
`MeshLinkPlanner`. O `GraphPlanner` continua responsável pelas operações comuns
sobre o cenário ampliado. Os arquivos originais do projeto são preservados.

## Sequência do SDK

```python
scenario = client.open_project(project, planner="mesh")
repeaters = scenario.add_repeaters(geo_base_url="http://features:8080")
candidates = scenario.build_candidate_edges()
metrics = scenario.compute_metrics(geo_base_url="http://features:8080")
solution = scenario.solve()
pruning = scenario.remove_unused_repeaters()
scenario.save_result()
```

1. `add_repeaters` executa o laço especializado: escolhe o próximo terminal,
   testa pontos servidos próximos com o planejador de enlaces, incorpora os
   repetidores da melhor proposta aceitável e atualiza a conectividade
   temporária para a rodada seguinte. O custo do destino até o backbone entra
   na comparação. Um terminal pendente pode ser tentado novamente depois que
   outro estudo acrescentar um repetidor. Não é construído o grafo final nessa
   chamada. O conjunto de postes não é inserido globalmente como rádios.
2. `build_candidate_edges` utiliza as regras de conectividade do GraphPlanner
   sobre os terminais, acessos originais e repetidores propostos. Não consulta
   features nem acrescenta rádios. Se o cenário não fornece regras RF, o
   planejador mesh fornece regras de proximidade com `final_degree`.
3. `compute_metrics` avalia somente os enlaces desse grafo, sem mudar os
   equipamentos ou executar a inclusão de repetidores. A implementação é a
   comum do GraphPlanner e aceita os lotes convencionais. O SDK mesh usa
   `bidirectional=True` para conservar o custo pelo pior sentido. Para graph e
   cell, o padrão continua sendo avaliar o sentido informado. As features
   brutas são reaproveitadas do cache.
4. `solve` é a operação comum de seleção de caminhos. Não adiciona nem remove
   rádios. O argumento opcional `max_edge_metric` limita a elegibilidade por
   segmento sem retirar os candidatos ou métricas da inspeção. Sem esse
   argumento, a API conserva o comportamento original. O SDK mesh reutiliza o
   `segment_threshold` do estudo de inclusão quando o argumento é omitido.
5. `remove_unused_repeaters` é a pós-etapa mesh: percorre os caminhos dos
   terminais obrigatórios e retira apenas repetidores propostos sem uso.
   Preserva todos os terminais e acessos originais, sem novas extrações RF.
6. `save_result` grava o resultado e os artefatos correspondentes.

Somente os acessos originais mantêm `connected=true` na seleção final. Os
ranks de entrada desses acessos são preservados. Um repetidor que ficou
servido durante a construção não se transforma em uma nova saída do backbone.

## Configuração

O SDK lê os postes de `[mesh.poles]`, os controles dos estudos de enlace em
`[mesh]` e os controles da inclusão em `[mesh.network]`:

```toml
[mesh.network]
parent_candidates = 3
corridor_m = 1500.0
final_degree = 3
```

O corredor limita as posições oferecidas a cada estudo. A busca filtra por
tecnologia, frequência, interface habilitada e capacidade de encaminhamento.
Na inclusão, o custo de cada segmento é o maior dos dois sentidos e deve
atender a `segment_threshold`. As buscas exploram todos os setores, inclusive
posições colineares com os extremos. Os ajustes de carga e profundidade da
árvore ficam para evolução posterior.

## Endpoints e responsabilidades

- `POST /planning/scenarios/{id}/mesh/add_repeaters`: inclusão de repetidores.
- `POST /planning/scenarios/{id}/candidate_edges/build`: construção comum dos
  candidatos; o seletor mesh utiliza o cenário ampliado já preparado.
- `POST /planning/scenarios/{id}/metrics/compute`: cálculo comum de métricas,
  sem ramo mesh executando rodadas.
- `POST /planning/scenarios/{id}/solution/solve`: solução comum do grafo,
  sem remoção automática de rádios.
- `POST /planning/scenarios/{id}/mesh/remove_unused_repeaters`: retirada dos
  repetidores propostos sem uso, depois da solução.

O serviço decide a topologia; o SDK lê arquivos, faz chamadas e salva os
resultados. Nenhum endpoint recebe caminhos locais do usuário. O atalho
`plan_mesh_network` permanece compatível, executando explicitamente essas
operações no núcleo do serviço. O fluxo recomendado é o exposto no notebook.

## Artefatos e inspeção

- As entradas `scenario.toml`, `nodes.csv` e `poles.csv` permanecem intactas.
- `features.json` contém features brutas reutilizáveis, sem custos derivados.
- `mesh_iterations/0000`, `0001` etc. registram os estados da inclusão.
- `mesh_expanded` recebe o cenário e inventário ampliados depois da inclusão.
  Esses arquivos podem ser examinados antes das operações comuns.
- `mesh_solution` recebe a configuração final e o inventário correspondente
  quando o resultado solucionado é salvo. O TOML com sites explícitos é
  autoritativo; o CSV é um inventário por site no fluxo de perfis. Sites
  complexos sem perfil único são representados somente no TOML.
- `result.json` informa a fase, as propostas, os repetidores selecionados,
  os efetivamente retirados e as pendências após a solução.

`show_mesh_iterations()` abre um único visualizador da construção, com a última
iteração selecionada. A lista permite voltar ao estado inicial `0000` ou a
qualquer estado posterior. Os símbolos distinguem acessos, repetidores e folhas;
as cores identificam também equipamentos ainda sem caminho. Somente enlaces
selecionados aparecem, com métricas e ranks. Clicar em um nó destaca seu caminho
até o backbone e apresenta os custos por salto. O parâmetro opcional
`iteration=0` altera apenas a seleção inicial. O HTML é salvo como
`mesh_iterations.html` na pasta do projeto e funciona sem consultar os serviços.

Depois de solucionar e salvar, `show_mesh_network()` utiliza a mesma apresentação
para a rede final, sem lista de iterações. Lê os nós, pais, ranks e enlaces do
resultado solucionado no nível principal, e não o último estado da construção.
O HTML é salvo como `mesh_network.html`. A seleção de um nó destaca todo o seu
caminho até o backbone. `show_network()` continua disponível para inspeção geral
dos enlaces vizinhos e de sua qualidade.

O retorno de `add_repeaters()` é o resultado completo da construção; o notebook
usa `construction` como nome dessa variável. A lista de repetidores está em
`construction["mesh_network"]["selected_repeaters"]`.

Para investigação detalhada, `show_mesh_study(step, attempt=1, kind="candidate")` inspeciona as alternativas
calculadas durante a inclusão. Todos os postes disponíveis no corredor são
exibidos; somente os enlaces avaliados têm linhas. Essa inspeção já está
 disponível depois de `add_repeaters`. `show_network(kind="candidate")` mostra
os candidatos globais depois da construção comum; `show_network()` mostra a
solução. O notebook `example_5_Mesh_network.ipynb` usa somente chamadas ao SDK.

Uma falha de extração é propagada, sem apresentar uma execução parcial como
concluída. As extrações concluídas ficam no cache para repetição. Os snapshots
são gravados depois da resposta da inclusão; não constituem retomada de job em
execução. Para comparar configurações, criar uma cópia do projeto antes de
alterar entradas. As saídas da própria pasta são atualizadas em nova execução.


## SDK v2 example 4: two demands with alternative POPs

`examples_v2/notebooks/v2_example_4_mesh_basic.ipynb` connects Copel and a synthetic western leaf toward two connected original POPs,
Guaíra and Itália, in one project.
The local terrain metric rejects hops longer than 4000 m during both search
and final scoring; this is a documented demonstration constraint, not a radio
range calibration. It uses `mesh.add_repeaters(parent_candidates=2)` rather than two fixed-parent
`propose_link` calls. Optional equipment is offered through the separate pole
inventory. The selected path is followed by normal candidate generation, full
Features metrics, solve and optional pruning. The default terrain-obstruction
metric requires `terrain_peak.vv_0`; the terrain-propagation-only group is not
sufficient. Original sites and infrastructure inputs remain intact.


Example 4 now explicitly tests the original four-site configuration with the
Graph planner first. The direct solve is copied to `studies/direct_baseline.json`
for comparison. Building these direct candidates resets the active Mesh engine
and uses original inputs; it is not an inspection of the previously expanded
network. The next Mesh phase uses two `add_repeaters(max_rounds=1)` calls. Each
continues latest construction state and displays `MeshExpansionView`; one round
is a required-interface study, not a single inserted repeater. Final Mesh
candidates are generated only after paused construction has been continued.


## Expanding a preserved network

Supply the links to retain in `net.candidate_edges` and leave the radios to
reconnect in the scenario. Supply only the installed forest, with at most
one external access per connected component. Do not supply the full pool
of alternative candidates. Mesh does not infer which links to remove or
which radios are expendable from an equipment inventory.

Set `preserve_planned_links = true` under `[mesh.network]` or pass
`preserve_planned_links=True` to `project.mesh.add_repeaters()` on the first
batch. Subsequent batches inherit the choice. The default is false for
compatibility. Keep `preserve_existing=True` when building candidates.

The starting RF and internal links form mandatory trees. Their actual costs
contribute to ranks and quality reports even above the search or solve cutoff.
A tree with an external access keeps its paths to that access. An isolated
tree can be entered at a reachable relay. RPL chooses the entry by advertised
rank plus link cost and propagates the installed paths from there before
accepting more offers. Parent direction can change. A tree without a viable
entry stays in the inventory and is reported disconnected.

Final candidate generation retains accepted construction paths and applies
the configured connectivity rules across the expanded network, including
repeaters added in later rounds. With no RF rules, preservation mode adds no
implicit proximity rule. New links, including construction links, compete
under the normal metric and cutoff. Only the starting forest is mandatory.
Pruning removes unused additions and solves again with the same protection.
An explicit parent proposal
cannot replace a protected link. Start a separate study to change the
protected forest. The original project and its results remain independent.
