import * as path from 'node:path';
import * as ec2 from 'aws-cdk-lib/aws-ec2';
import * as ecs from 'aws-cdk-lib/aws-ecs';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as elbv2 from 'aws-cdk-lib/aws-elasticloadbalancingv2';
import { Construct } from 'constructs';

// Repository root from the compiled output location (Plan 45 D1):
// infra/dist/src/stacks/fargate-api.js -> four levels up = repo root.
export const REPO_ROOT = path.join(__dirname, '..', '..', '..', '..');

// Baseline excludes for the repo-root Docker build context (Plan 45 D1).
// Add-only: entries may be appended, never removed. Without them the
// synth asset hash churns on every node_modules/.venv change and the
// staging copy swallows the whole tree.
export const RUNTIME_ASSET_EXCLUDES: string[] = [
  '.git',
  '.kilo',
  '.venv',
  '**/node_modules',
  'infra/node_modules',
  'infra/cdk.out',
  // Plan 52 (principal-adjudicated, loop 1): the gated synth writes
  // to infra/cdk.out-lambda inside this same repo-root context;
  // without this entry asset staging recursively copies its own
  // tmp tree (ENAMETOOLONG). Add-only per the contract above.
  'infra/cdk.out-lambda',
  'infra/dist',
  'mutants',
  '**/__pycache__',
  'apps/web/dist',
  'apps/web/node_modules',
  'scripts/gates/artifacts',
  // Loop 1 (generated-tree gate poisoning): test/benchmark/doc trees are
  // outside the Dockerfile COPY closure; staging them lets root pytest
  // collect staged test copies from infra/cdk.out. Add-only (Plan 45 D1).
  'tests',
  '**/tests',
  'scripts',
  'features',
  'benchmarks',
  'docs',
  'src',
];

export interface FargateApiProps {
  containerName: string;
  image: ecs.ContainerImage;
  healthCheck: { path: string; matcher: string };
  taskRole?: iam.Role;
  environment?: { [key: string]: string };
  secrets?: { [key: string]: ecs.Secret };
}

export interface FargateApi {
  vpc: ec2.Vpc;
  cluster: ecs.Cluster;
  taskDefinition: ecs.FargateTaskDefinition;
  service: ecs.FargateService;
  loadBalancer: elbv2.ApplicationLoadBalancer;
  listener: elbv2.ApplicationListener;
}

// Shared ECS Fargate + ALB shape for both APIs (Plan 31 D2): constructed
// public-only VPC, cluster, task definition, service, internet-facing ALB
// with an HTTP :80 listener forwarding to the container. Constructs are
// created directly on the passed scope (the stack) with the same ids and
// order the per-stack code used, so construct paths and logical IDs are
// unchanged; this is a plain function, not a nested Construct.
export function createFargateApi(
  scope: Construct,
  props: FargateApiProps,
): FargateApi {
  const vpc = new ec2.Vpc(scope, 'Vpc', {
    natGateways: 0,
    maxAzs: 2,
    subnetConfiguration: [
      {
        name: 'Public',
        subnetType: ec2.SubnetType.PUBLIC,
        cidrMask: 24,
      },
    ],
  });

  const cluster = new ecs.Cluster(scope, 'Cluster', { vpc });

  const taskDefinition = new ecs.FargateTaskDefinition(scope, 'TaskDefinition', {
    cpu: 256,
    memoryLimitMiB: 512,
    ...(props.taskRole ? { taskRole: props.taskRole } : {}),
  });

  taskDefinition.addContainer(props.containerName, {
    containerName: props.containerName,
    image: props.image,
    portMappings: [{ containerPort: 8080 }],
    ...(props.environment ? { environment: props.environment } : {}),
    ...(props.secrets ? { secrets: props.secrets } : {}),
  });

  if (taskDefinition.executionRole) {
    for (const secret of Object.values(props.secrets ?? {})) {
      secret.grantRead(taskDefinition.executionRole);
    }
  }

  const service = new ecs.FargateService(scope, 'Service', {
    cluster,
    taskDefinition,
    desiredCount: 1,
    assignPublicIp: true,
    vpcSubnets: { subnetType: ec2.SubnetType.PUBLIC },
  });

  const loadBalancer = new elbv2.ApplicationLoadBalancer(scope, 'LoadBalancer', {
    vpc,
    internetFacing: true,
    vpcSubnets: { subnetType: ec2.SubnetType.PUBLIC },
  });

  const listener = loadBalancer.addListener('HttpListener', {
    port: 80,
    protocol: elbv2.ApplicationProtocol.HTTP,
  });
  listener.addTargets('ServiceTargets', {
    port: 8080,
    healthCheck: {
      path: props.healthCheck.path,
      healthyHttpCodes: props.healthCheck.matcher,
    },
    targets: [
      service.loadBalancerTarget({
        containerName: props.containerName,
        containerPort: 8080,
      }),
    ],
  });

  return { vpc, cluster, taskDefinition, service, loadBalancer, listener };
}
