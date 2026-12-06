-- ============================================================================
-- Neon (https://neon.com) · Inicialização do banco "Servidores do Executivo"
-- ----------------------------------------------------------------------------
-- Como usar: abra o SQL Editor do projeto no Neon, cole o conteúdo inteiro
-- deste arquivo e clique em Run.
--
-- O script é seguro para rodar várias vezes (todos os comandos checam se o
-- objeto já existe) e termina com uma consulta de conferência.
-- ============================================================================

BEGIN;

-- 1) Extensão de trigramas, necessária para buscas por similaridade e LIKE '%x%'
create extension if not exists pg_trgm;

-- 2) Tabelas de domínio (referenciadas pela tabela principal)
create table if not exists uf (
    sigla char(2) primary key,
    nome  text    not null
);

create table if not exists cargo (
    id         serial primary key,
    nome       text not null unique,
    nome_busca text not null
);

create table if not exists orgao (
    id         serial primary key,
    nome       text not null unique,
    nome_busca text not null
);

-- 3) Tabela principal: um registro por servidor (ativo ou aposentado)
create table if not exists servidor (
    id                 bigserial primary key,
    nome               text not null,
    nome_busca         text not null,
    cpf_mascarado      text,
    matricula          text,
    situacao           text not null check (situacao in ('ATIVO', 'APOSENTADO')),
    cargo_id           integer references cargo (id),
    orgao_id           integer references orgao (id),
    uf                 char(2) references uf (sigla),
    tipo_aposentadoria text,
    data_ingresso      date,
    data_aposentadoria date,
    fonte              text not null
);

-- 4) Controle do ETL: evita reimportar um arquivo que já foi carregado
create table if not exists controle_importacao (
    arquivo      text primary key,
    linhas       integer not null,
    importado_em timestamptz not null default now()
);

-- 5) Carga das 27 unidades da federação (ignora as que já existirem)
insert into uf (sigla, nome)
select v.sigla, v.nome
  from (values
        ('AC', 'Acre'),                ('AL', 'Alagoas'),
        ('AM', 'Amazonas'),            ('AP', 'Amapá'),
        ('BA', 'Bahia'),               ('CE', 'Ceará'),
        ('DF', 'Distrito Federal'),    ('ES', 'Espírito Santo'),
        ('GO', 'Goiás'),               ('MA', 'Maranhão'),
        ('MG', 'Minas Gerais'),        ('MS', 'Mato Grosso do Sul'),
        ('MT', 'Mato Grosso'),         ('PA', 'Pará'),
        ('PB', 'Paraíba'),             ('PE', 'Pernambuco'),
        ('PI', 'Piauí'),               ('PR', 'Paraná'),
        ('RJ', 'Rio de Janeiro'),      ('RN', 'Rio Grande do Norte'),
        ('RO', 'Rondônia'),            ('RR', 'Roraima'),
        ('RS', 'Rio Grande do Sul'),   ('SC', 'Santa Catarina'),
        ('SE', 'Sergipe'),             ('SP', 'São Paulo'),
        ('TO', 'Tocantins')
       ) as v (sigla, nome)
on conflict (sigla) do nothing;

-- 6) Índices de busca exata e filtros (B-Tree)
create index if not exists idx_servidor_nome_exato on servidor using btree (nome_busca text_pattern_ops);
create index if not exists idx_servidor_situacao   on servidor using btree (situacao);
create index if not exists idx_servidor_uf         on servidor using btree (uf);
create index if not exists idx_servidor_cargo      on servidor using btree (cargo_id);
create index if not exists idx_servidor_orgao      on servidor using btree (orgao_id);
create index if not exists idx_servidor_cargo_uf   on servidor using btree (cargo_id, uf);
create index if not exists idx_servidor_orgao_uf   on servidor using btree (orgao_id, uf);

-- 7) Índices GIN de trigramas (busca parcial e por similaridade)
create index if not exists idx_servidor_nome_trgm on servidor using gin (nome_busca gin_trgm_ops);
create index if not exists idx_cargo_trgm         on cargo    using gin (nome_busca gin_trgm_ops);
create index if not exists idx_orgao_trgm         on orgao    using gin (nome_busca gin_trgm_ops);

-- 8) View consumida pela API (junta servidor + cargo + órgão + UF)
create or replace view vw_servidor as
select s.id,
       s.nome,
       s.nome_busca,
       s.cpf_mascarado,
       s.matricula,
       s.situacao,
       c.nome  as cargo,
       o.nome  as orgao,
       s.uf,
       u.nome  as uf_nome,
       s.tipo_aposentadoria,
       s.data_ingresso,
       s.data_aposentadoria,
       s.cargo_id,
       s.orgao_id
  from servidor s
  left join cargo c on c.id    = s.cargo_id
  left join orgao o on o.id    = s.orgao_id
  left join uf    u on u.sigla = s.uf;

COMMIT;

-- 9) Conferência: deve listar 5 tabelas (cargo, controle_importacao, orgao, servidor, uf)
--    e a view vw_servidor. A tabela "uf" deve ter 27 linhas.
select table_name, table_type
  from information_schema.tables
 where table_schema = 'public'
   and table_name in ('uf', 'cargo', 'orgao', 'servidor', 'controle_importacao', 'vw_servidor')
 order by table_name;
